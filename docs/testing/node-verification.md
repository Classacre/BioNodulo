# Verifying a node

How to show that a step works. How to write one, and what to do with one whose tool is
gone, is in [Writing a step](../node-authoring.md).

## Provisioning

- Verify the exact package or vendor artifact exists for the target platform
  and provides a headless executable accepting the node's arguments.
- Check that each required executable has an environment provisioning spec.
  Specify the executable path inside multi-platform vendor archives explicitly.
- Record the SHA-256 of a vendor archive in `PROGRAM_SHA256`
  (`bionodulo/execution/external_binary.py`), from the maker's own page where
  it publishes one. Without it the program is not used.
- Test from the locked environment, including transitive dependencies. A binary
  on the developer's PATH is not evidence that the deployed environment has it.
- Record why an older version is pinned when newer releases do not provide a
  compatible artifact. Update source locks and family tests together.
- Match reference-data versions to the tool, and use fixtures compatible with
  those references.

## Execution and outputs

- Compare the planned paths with those in the command. `PLAN_OUTPUTS` gets the
  folder of the step and adds `NODE_ID` itself. `{output}` in the command, and
  `inputs["output"]` in `render_command`, already end in `NODE_ID`. Adding it a second
  time writes outside the planned place ([outputs](../node-authoring.md#outputs)).
- Execute the real command with representative inputs and independently check
  meaningful output: records, nonempty matrices or expected measurements.
  Successful exit and file existence alone are insufficient.
- Verify outputs before publishing shared cache entries.
- Exercise paths containing spaces and avoid assumptions about a display,
  writable home directory or network access during execution.

## Catalog and deployment

Run `make catalog` and commit what it writes.

A step reaches the cloud with a release, which builds the image of the hosted
editor and of the worker from one commit. When a step is not known there, compare
first: `GET /api/health` of the hosted editor names its `commit` and its
`catalog_digest`, and SITE `packages/types/release/app-release.json` the released ones. See the
[Samtools canary](samtools-catalog-canary.md) for a run from end to end.

## Reporting evidence

Record the source/runtime version, command, fixture, output check and remaining
limitations. Distinguish unit tests, environment checks and actual execution.
Use the run's supported event/log path: module logging may not reach stored
workflow logs, and retained logs may be truncated.
