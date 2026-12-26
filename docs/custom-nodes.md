# Custom steps

A custom step is a Python class of your own that the app loads beside the steps it
ships with. The full guide, with examples, is on the website:
[Custom nodes on desktop](https://docs.bionodulo.com/desktop/custom-nodes). The
file [`example_node.py.example`](../custom_nodes/example_node.py.example) holds a
command step and a plain Python step that run as they are. This page says what the
app does with such a file. Everything else a step can do is in
[Writing a step](node-authoring.md).

## Where they are loaded

- From the folder `custom_nodes` in the workspace, or the one that
  `custom_nodes_dir` in `bionodulo.yaml` names (`bionodulo/core/config.py`).
- Once, when the app starts (`create_app` in `server.py`). A run from the command
  line loads them too (`bionodulo/execution/headless.py`). Start the app again
  after a change.
- Not in the hosted editor and not in the cloud. A step is Python code that runs
  with your rights, so use only code you trust.

`bionodulo/nodes/custom_nodes.py` takes three forms. It skips names that begin
with `_`.

| Form | What to know |
| --- | --- |
| A file `my_steps.py` | It is loaded under a private name, so it may be called like any Python module |
| A folder with `__init__.py` | The name of the folder becomes the name of a Python module, and `from .nodes import MyStep` works. A folder that is called like a module of Python, or like one that is installed, is refused. The log says why |
| A folder with `bionodulo.toml` | `[package]` needs `name` and `version`. `description`, `repository`, `entrypoints` and `requirements` are optional. `entrypoints` are module names without `.py`, by default `__init__`. The name of the folder cannot be refused, but the folder cannot import itself by that name. In an entry point other than `__init__`, `from .helpers import x` fails |

A class is a step when it extends `BaseNode` or `CommandNode` and has a `NODE_ID`.
Begin the id with something of your own. An id that a shipped step has replaces
that step in the whole app, and of two custom steps with one id the last one
counts, in the order of the file names. The form `biotools_` with 32 hexadecimal
digits is reserved.

## Inputs, files and errors

- The command of a step writes to `{output}`, and a `PLAN_OUTPUTS` of your own
  names the files in the same folder, `Path(output_dir) / cls.NODE_ID`. A step
  whose files are missing afterwards fails.
- An input that takes a password or a key is hidden on the screen when its name
  says so, like `api_key`, `db_password` or `token`. `"password": True` hides one
  with another name, and `"password": False` shows one whose name only reads like a
  secret. This changes only what the editor shows. The value is saved with the
  workflow and handed to the step like any other.
- An input with a type of your own, such as `MODEL_NAME`, counts as a file. A text
  like `org/model` in it leads to no file, so the result is never stored and the
  step runs every time. Use `STRING` for text.
- Let errors through. The step then fails and shows the message.

## Tools and versions

A step that needs no package needs no environment and is ready at once. Otherwise:

- `REQUIRED_CONDA_PACKAGES` are installed with the workflow. A version stands
  behind the name: `"samtools==1.20"`. `=1.20` is any 1.20.x, and `>=1.2,<2` works
  too. The fields `PACKAGE_CONSTRAINTS`, `CONDA_PACKAGE_CONSTRAINTS` and
  `ENVIRONMENT["package_constraints"]` count as well
  (`bionodulo/environments/custom_steps.py`).
- The version you name is the one that is installed, also where the app shares
  another. When another step in the same environment needs a different one, the
  workflow is refused, and the message names both steps and the package.
- `ENVIRONMENT = {"type": "pixi", "name": "my-tools"}` gives the step an
  environment of its own.
- An R package in `REQUIRED_R_PACKAGES` that the app cannot turn into a conda
  package is reported as missing, before and after the installation. Put
  `r-<name>` or `bioconductor-<name>` into `REQUIRED_CONDA_PACKAGES` as well.
- On a Mac, a version without a macOS package cannot be installed. The
  installation then names the package.
- A program that the step downloads needs the SHA-256 of its archive as `"sha256"`
  in `ENVIRONMENT`. Without it the step stops
  (`bionodulo/execution/external_binary.py`).

## Python packages

A step runs in the Python of the app. What it imports beyond that goes into a
`requirements.txt` in the folder of the step's file, written as for pip
(`bionodulo/manager/requirements_file.py`).

- The app compares the file with its own Python and does not install anything.
  Issues names what is missing and shows the command. Run it, then start the app
  again.
- All files that lie directly in `custom_nodes` share the one `requirements.txt`
  there. A step that needs its own gets a folder.
- A package that is missing when the file is loaded is seen in the log only, because
  the step is then not there. Import it inside `run` to see it in Issues.
- `requirements` in `bionodulo.toml` are recorded and not checked.

## Stop

When a run is stopped, a step whose `run` awaits and only waits, for a clock, a file
or the network, is broken off after half a second. It needs no code for that, in
loops, groups and Sub-Workflows too (`until_stopped` in
`bionodulo/execution/engine/scheduler.py`).

- A `run` without an `await` works in a thread (`execute_node` in `node_runner.py`
  beside it). It is not broken off and holds up Stop until it is done. Wait with
  `await asyncio.sleep(...)` and not with `time.sleep`. In long work ask
  `context.cancel_event.is_set()` now and then, and return when it says yes.
- To put something in order, use `finally` or watch `context.cancel_event`.
- What the step returns or raises after it was broken off does not count. It is
  cancelled: nothing is stored, and no retry and no catch branch acts.
- A step is not broken off while a program or a thread of `asyncio.to_thread` is at
  work. A program is ended by the stop itself. Long work in a thread looks at
  `context.cancel_event` between two blocks.
- Start programs with `context.run_command`, and threads with a directly awaited
  `asyncio.to_thread`. `asyncio.wait_for` around it is fine. A thread that is
  started in a task of its own (`asyncio.gather`, `create_task`) or with
  `loop.run_in_executor` is not seen: the step is left while the thread goes on
  writing.
- A step that reads from the network with `asyncio.StreamReader` is taken for one
  that runs a program, and is not broken off.

How the engine does this stands in [The engine](architecture/engine.md#stop), and what
Stop does not do in [Known limits](architecture/limits.md#runs-loops-and-retries).

## When a step is not there

The app starts without a step it cannot load. The log says why:

- *Failed to load module*: an error in the file, or an import that failed. The
  whole file is left out.
- *Custom step class ... was not loaded*: one class was refused. The other steps of
  the file are there.
- *Custom node package ... was not loaded*: the name of the folder is taken.

`GIT_URL` is the address of your code. It is shown to a person who opens a workflow
and lacks the step. Nothing is fetched from it. A step without one gives a warning
in the log.
