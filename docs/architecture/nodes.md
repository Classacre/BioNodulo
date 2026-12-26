# The node library

A node class declares inputs, outputs and what to run. This page says how the app finds
the classes and which files about them are generated. How to write one is in the
[guide to writing a step](../node-authoring.md), and for a step of your own in
[custom steps](../custom-nodes.md).

| Module in `bionodulo/nodes/` | What it does |
| --- | --- |
| `registry.py` | `NodeRegistry`: finds, imports and describes nodes |
| `base.py`, `command_node.py` | The two base classes |
| `builtin/<family>_family/` | The shipped steps |
| `custom_nodes.py` | The loader for a person's own steps |
| `node_info.py` | What the editor is told about a node |
| `registry_catalog.py` | Reads the bio.tools catalogue |
| `declarative_cwl.py`, `import_cwl.py` | Steps made from CWL descriptions |

## Finding a node

The server starts without importing the builtin nodes. `node_index.json` names the module
of each node, and `node_metadata.json` holds what the editor is told. A module is imported
the first time one of its nodes is looked up. When one of the two files is missing or
damaged, or they do not name the same nodes, the server logs it and imports everything at
the start; `BIONODULO_EAGER_BUILTINS=1` asks for that. A source checkout also warns once
when modules changed after the files were made.

**Backend code gets classes from the registry and never imports a builtin module.** A
class registers itself when its module is imported, and node bodies run in worker threads.
So that a body never imports a builtin module for the first time while another thread
does, `node_deferred_imports.json` lists what a family imports inside functions, and the
registry imports those with the family. An import that fails because another thread was at
it is retried; another failure is kept and tried again after a few seconds.

`GET /api/object_info` is built once for each change of the registry and answered with an
ETag. The hosted editor reads the same content as a static file; see
[the seam with the cloud](cloud-seam.md#the-shared-editor).

## Custom steps, CWL and bio.tools

- **Custom steps** are loaded from `custom_nodes/` of the workspace, never in the shared
  editor. A class that the registry refuses, or that cannot describe its inputs, is left
  out alone; the other steps of its file are loaded, and the log and `import_errors` name
  the class and the reason.
- **CWL steps** come from descriptions and share the registry and the engine. See
  [CWL](../cwl-integration.md) for what they can do. Whether importing CWL is a feature of
  the product is an open choice.
- **bio.tools entries** only describe a tool and refuse to run. They come from
  `generated/biotools_catalog.sqlite.gz`, unpacked below `BIONODULO_CACHE_DIR` or the
  folder for temporary files. An entry that was looked up never joins the full listing, so one
  lookup does not change what every editor downloads. Building the catalogue is a matter of
  `nodes/generation/`; the reader does not import it.

Ids of older nodes and old import paths are still needed by saved workflows and custom
steps. That no import is found does not show that a module is unused.

## Generated files

**Never edit a generated file by hand, and never pick a side in a merge conflict:
generate it again.** `make catalog` runs `gen_node_index.py` and then `compile_catalog.py`; the order
matters. Both take `--check`.

```mermaid
flowchart LR
  steps[Node classes] --> gen[scripts/gen_node_index.py]
  gen --> files[node_index.json<br/>node_metadata.json<br/>node_deferred_imports.json]
  files --> comp[scripts/compile_catalog.py]
  semantic[semantic_contracts.json] --> comp
  comp --> lock[catalog.lock.json<br/>with the digest]
  files --> registry[NodeRegistry]
  registry --> api["/api/object_info"]
  lock --> release[Health answer, release,<br/>worker image]
```

| File | Written by | Read by |
| --- | --- | --- |
| `bionodulo/nodes/node_index.json`, `node_metadata.json`, `node_deferred_imports.json` | `scripts/gen_node_index.py` | The registry |
| `bionodulo/nodes/generated/catalog.lock.json` | `scripts/compile_catalog.py` | `/api/health`, the release, the worker image |
| `bionodulo/nodes/generated/semantic_contracts.json` | No script: it is kept by hand | `nodes/semantic_contracts.py`, the digest |
| `bionodulo/nodes/generated/biotools_*` | `nodes/generation/` | `registry_catalog.py` |
| Steps of csvtk, seqkit, seqfu, taxonkit, unikmer, vcflib and EMBOSS | `scripts/generate_*_nodes.py`, with `scripts/node_corrections/` and `scripts/emboss_corrections/` | Tests generate them again and compare |
| `bionodulo/environments/platform_support.py` | `scripts/solve_macos_locks.py` | `environments/plan.py` |
| `contract/` | `python -m bionodulo.contract export --out contract` | The editor and the website |
| `mcp/src/bionodulo_mcp/_vendored/` | `mcp/scripts/vendor_masking.py` | The MCP package |
| `web/src/generated/curatedTemplateInputs.ts` | `web/scripts/gen-curated-template-inputs.mjs` | The editor |

The [script map](../../scripts/README.md) has the full list. Environment locks are
explained in [development](../development.md#dependencies-and-locks).

The subcommand generator reads the `--help` pages of a tool, and the help line of each flag
decides which check its value gets (`written_name_kind`): a flag that names a file or folder
to write, a prefix, an ending or a scratch folder. So generating the steps again keeps the
[rules for names](steps.md#what-a-step-may-write).

`templates/`, `data/` and `tests/fixtures/` hold committed inputs. What lies under
[reports](../../reports/README.md) is dated evidence with its reproduction notes, not state
of the app, and is never deleted.
