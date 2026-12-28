# Script map

Run a script from the repository root as `python -m scripts.<name>`, with the
project's Python environment. `--help` lists the options of the scripts that
parse a command line. CI, `make` and the release workflows call the build gates
by file path; both forms work there. A new script gets a row here.

Status: **gate** fails a build when it fails; **release** runs in a release;
**operator** is run by hand when its subject changes; **research** produces
evidence and is not part of the product; **pending** waits for a decision on
whether it stays.

## Build gates and releases

| Script | What it does | Status | Used by |
| --- | --- | --- | --- |
| `gen_node_index.py` | Writes `node_index.json`, `node_metadata.json` and `node_deferred_imports.json`; `--check` detects drift | gate | `make catalog`, CI, desktop release, tests |
| `compile_catalog.py` | Writes the catalog lock whose `catalog_digest` the release gives the worker image and the website; `--check` detects drift. Run it after `gen_node_index.py` | gate | `make catalog`, CI, tests |
| `check_node_environments.py` | Asks the solver about each node's packages, and about each named environment with all of its nodes in one workflow, which tools stand beside samtools and bcftools, and whether a Python tool would miss a module when it starts; installs nothing. Needs the channels. `--write-names` refreshes the package names and the exact versions in `tests/fixtures/conda_packages.json`, the answers in `tests/fixtures/tools_beside_samtools.json` and what each Python tool imports in `tests/fixtures/python_tool_imports.json` | gate | `.github/workflows/audit.yml` (weekly) |
| `python_tool_imports.py` | Reads the source of a conda package for modules that Python or setuptools dropped; no command of its own | gate | `check_node_environments.py`, tests |
| `audit_template_environment_locks.py` | Every bundled template resolves to a committed environment lock | gate | `make`, CI, tests |
| `mypy_ratchet.py` | The mypy error count may not grow | gate | `make typecheck`, CI |
| `secret_scan_range.py` | Which commits the secret scan of a push or pull request reads, merged ones included | gate | `.github/workflows/secret-scan.yml`, `tests/ci` |
| `node_linter.py` | Structural rules every builtin node keeps. `--bypass` reports tools whose bypass looks as if it passes the wrong data on (a report, not a gate) | gate | tests |
| `set_version.py` | Writes the product version into every file that declares it. The same commit adds `docs/releases/<version>.md` | release | by hand, tests (consistency) |
| `cloud_sync.py` | Releases a green main commit to the cloud; `--help` lists the steps | release | `.github/workflows/cloud-sync.yml`, `tests/ci` |

## Generators

| Script | What it does | Status | Used by |
| --- | --- | --- | --- |
| `generate_subcommand_nodes.py` | One node per subcommand from cobra `--help` flag tables (csvtk, seqkit, seqfu, taxonkit, unikmer). `--required-dir` supplies probed required flags | operator | tests (regenerates the committed nodes) |
| `generate_vcflib_nodes.py` | Nodes for the vcflib binaries from their `--help` pages | operator | tests (same) |
| `generate_emboss_nodes.py` | EMBOSS nodes from the suite's ACD parameter definitions, with the per-node entries of `emboss_corrections/` | operator | tests (regenerates the committed nodes) |
| `dump_tool_help.py` | Captures the `--help` pages the generators read, from a digest-pinned image | operator | `generate_vcflib_nodes.py` |
| `solve_env_lock.py` | Solves one workflow environment and publishes its lock to the shared cache | operator | by hand |
| `solve_macos_locks.py` | Records which platforms each committed environment solves for, in `bionodulo/environments/platform_support.py`; `--check` reports a stale table; `--library` reports which steps and templates a Mac gets its tools for. `--write` takes every committed environment, so it also adds `db446556e9c86920` (ROBUST Designer), which is left out on purpose because its template needs Dorado on Linux: do not commit that entry | operator | by hand |
| `gen_chart_letters.py` | Draws the letters of the chart pictures, `bionodulo/nodes/builtin/visualization_family/chart_letters.py`, from the font file you name; needed only for another font or more letters | operator | by hand |
| `relayout_templates.py` | Lays out templates and draws their thumbnails. Naming no template rewrites all of them, hand-made layouts included; `--render-only` redraws a picture without moving a node | operator | tests (thumbnails) |

The captured inputs of the three node generators are retained in
`reports/node-expansion/generator-inputs.zip`. Unpack them first, then use the
commands in [GENERATION.md](../reports/node-expansion/GENERATION.md):

```sh
python -c "import zipfile; zipfile.ZipFile('reports/node-expansion/generator-inputs.zip').extractall('reports/node-expansion/generator-inputs')"
python -m scripts.generate_subcommand_nodes \
    --help-dir reports/node-expansion/generator-inputs/artifacts/csvtk-help --binary csvtk \
    --family bionodulo/nodes/builtin/csvtk_family --manifest reports/node-expansion/csvtk-generated.json \
    --commit v0.31.0 --required-dir reports/node-expansion/generator-inputs/artifacts/csvtk-required \
    --skip-subcommands version
```

A generated node file is never edited by hand: the tests generate every family
again and compare. What a help page gets wrong or leaves out about one node is
entered in `scripts/node_corrections/`, in the file of its group of nodes (for
example `csvtk_1.py`); the docstring of the package lists the entries. Then
generate the family again and commit the correction, the node files and the
manifest together. What was found while the EMBOSS steps were made is in
[EMBOSS-EXPANSION-FINDINGS.md](../reports/node-expansion/EMBOSS-EXPANSION-FINDINGS.md).

## Research and receipts

| Script | What it does | Status | Used by |
| --- | --- | --- | --- |
| `sync_biotools_registry.py` | Downloads a verified bio.tools snapshot; `--search` looks through one | operator | [registry sync guide](../reports/biotools_registry/SYNC.md) |
| `audit_biotools_coverage.py` | Coverage of a snapshot against the nodes, the per-accession expansion ledger and the ranked worklist of uncovered tools. The rules changed since the ledger under `reports/` was written, so do not compare a new one with it | research | [registry sync guide](../reports/biotools_registry/SYNC.md), tests |
| `diff_registry_snapshots.py` | Additions, removals and changes between two snapshots | research | tests |
| `verify_registry_toolbox.py` | Every snapshot record has a definition that cannot run; `--api` checks the same through a running local app | operator | [toolbox guide](../docs/cwl-integration.md#the-biotools-reference-toolbox) |
| `run_local_queue_receipt.py` | Runs a template (or `--all`) through the executor and keeps the receipt; `--provision` installs its environment first | research | `reports/run-receipts` |
| `run_container_receipt.py` | Runs one node's own command in a digest-pinned container without network | research | `reports/run-receipts` |
| `run_samtools_chain.py` | The samtools chain in one container, reporting planned outputs that never appear | research | `reports/run-receipts` |
| `verify_emboss_nodes.py` | Runs generated nodes in the pinned image and checks exit status and declared outputs | research | `reports/run-receipts` |
| `roundtrip_fidelity.py` | Exports each template to other workflow formats, imports it again and scores the loss | research | tests |
| `execute_contract_chain.py`, `run_contract_demo.py`, `evaluation/` | Thesis demonstrations and evaluation; each docstring names its fixtures | pending | tests (`evaluation/`) |
| `build_catalog_ledger.py`, `node_source_identity.py` | The sealed legacy-node ledger; nothing in the build reads it | pending | `tests/catalog/test_ledger.py` |

`_receipt_common.py` holds what the receipt scripts share. The declarative CWL
commands are not here: see `python -m bionodulo.nodes.generate_registry --help`,
and `python -m bionodulo.nodes.generation.oci_audit --help` for the OCI image
audit. `python -m bionodulo.nodes.catalog_digest` prints the digest that a release
compares, and the [contract](../contract/README.md) has its own export command.
Scripts of the other parts are in `web/scripts/`, `desktop/scripts/` and
`mcp/scripts/`, and the guides of those parts name them.

`reports/biotools_registry/completeness_report.json` and
`inference_agreement.json` are historical evidence from retired tools, not
current registry coverage or scientific validation.
