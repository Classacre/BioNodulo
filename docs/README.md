# Documentation

The index of the guides in this repository. How to use BioNodulo is described at
[docs.bionodulo.com](https://docs.bionodulo.com), and how to install it in the
[project README](../README.md).

## Workflows and steps

- [Workflow templates](templates.md)
- [Workflow portability](workflow-portability.md): what an exported pipeline holds, how to start it, and the way back
- [Tool Atlas](tool-atlas.md): the shipped steps and their connections
- [Custom steps](custom-nodes.md): a step of your own
- [Writing a step](node-authoring.md) that ships with BioNodulo
- [CWL tools and the bio.tools catalogue](cwl-integration.md)

## Changing the application

- [Guide for people and agents](../AGENTS.md): commands, ports, rules, the seam with the
  website, releases
- [Development and checks](development.md): setup, tests, what CI runs
- [Architecture](architecture.md): one page on the whole, with a page behind it
  for each part and one for the [known limits](architecture/limits.md)
- [The assistant](assistant-harness.md): turns, tools and literature research
- [Design tokens](DESIGN_TOKENS.md): colours, sizes and themes of the editor
- [Local execution on Windows](desktop/windows-local-execution.md)
- [Verifying a node](testing/node-verification.md) and the
  [Samtools cloud canary](testing/samtools-catalog-canary.md)
- [Decisions](decisions/README.md) and their reasons
- [Maintenance scripts](../scripts/README.md)

## Parts with a guide of their own

- [Desktop app](../desktop/README.md) and its
  [release checklist](../desktop/RELEASE_CHECKLIST.md)
- [MCP server](../mcp/README.md)
- [Plugins for AI clients](../integrations/README.md)
- [Editor inside an AI client](../web/src/mcp/README.md)
- [Contract with the website](../contract/README.md)

## Releases and evidence

- [Release notes](releases/): one file for each version. The desktop release takes its
  text from it (`desktop/scripts/release-notes.mjs`), so a new version needs one.
- [Reports](../reports/README.md): dated measurements and how to repeat them
- [Third-party notices](../THIRD_PARTY_NOTICES.md)

## Where a document belongs

Guides stand in `docs/`, workflow templates in `templates/`, dated evidence in `reports/`.
Finished plans and instructions for one task live in the Git history. A new guide gets a line
here; `tests/test_docs_links.py` fails for one that this page does not lead to.
