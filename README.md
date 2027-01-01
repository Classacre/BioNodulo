<p align="center">
  <img src=".github/assets/logo.svg" alt="BioNodulo logo" width="96" />
</p>

<h1 align="center">BioNodulo</h1>

<p align="center">
  <strong>Build, run and share bioinformatics workflows — node by node.</strong><br />
  Desktop · Cloud · Your AI assistant
</p>

<p align="center">
  <a href="https://github.com/Classacre/BioNodulo/releases"><img src="https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fraw.githubusercontent.com%2FClassacre%2FBioNodulo%2Fmain%2Fweb%2Fpackage.json&amp;query=%24.version&amp;label=version&amp;color=0d9488&amp;style=flat-square" alt="Current app version" /></a>
  <a href="https://github.com/Classacre/BioNodulo/actions/workflows/ci.yml"><img src="https://github.com/Classacre/BioNodulo/actions/workflows/ci.yml/badge.svg?branch=main" alt="Main branch CI status" /></a>
  <a href="https://github.com/Classacre/BioNodulo/actions/workflows/secret-scan.yml"><img src="https://github.com/Classacre/BioNodulo/actions/workflows/secret-scan.yml/badge.svg?branch=main" alt="Secret scanning status" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/Classacre/BioNodulo?color=2563eb&amp;style=flat-square" alt="GPL-3.0 license" /></a>
  <a href="desktop/README.md"><img src="https://img.shields.io/badge/platforms-Windows%20%7C%20macOS%20%7C%20Linux-475569?style=flat-square" alt="Desktop platforms: Windows, macOS and Linux" /></a>
</p>

<p align="center">
  <a href="https://cloud.bionodulo.com/build/"><img src="https://img.shields.io/badge/Open_Cloud_App-0d9488?style=for-the-badge" alt="Open the cloud app" /></a>
  <a href="https://bionodulo.com/download"><img src="https://img.shields.io/badge/Download_Desktop-2563eb?style=for-the-badge" alt="Download the desktop app" /></a>
  <a href="https://docs.bionodulo.com"><img src="https://img.shields.io/badge/Read_the_Docs-475569?style=for-the-badge" alt="Read the documentation" /></a>
  <a href="https://docs.bionodulo.com/mcp/clients"><img src="https://img.shields.io/badge/Connect_Your_AI-7c3aed?style=for-the-badge" alt="Connect your AI assistant" /></a>
</p>

BioNodulo is an open-source visual workflow editor for bioinformatics. You connect
tools on a canvas, choose inputs and settings, and follow each step through its
status, log and results. It runs as a desktop app, in the browser with cloud
compute, and inside AI clients that can show an app.

<p align="center">
  <img src=".github/assets/screenshots/cloud-app-mcp.png" alt="BioNodulo full cloud editor with a sample counts workflow, cloud account controls and console" width="900" /><br />
  <em>The cloud editor, shown with sample data in an MCP test host.</em>
</p>

## What you can do

| | |
| --- | --- |
| **Build visually** | Connect typed inputs and outputs, or start from a [bundled template](docs/templates.md). |
| **Find tools** | Search the node library, and see in the [Tool Atlas](docs/tool-atlas.md) which tools fit together. |
| **Run where you work** | On your own computer, or in the cloud with an account and credits. The app installs the tools a workflow needs. |
| **Work with an AI** | Let the built-in assistant or your own AI client draft and change a workflow and read its results. |
| **Share and reproduce** | Work on a workflow together, [export it](docs/workflow-portability.md) as a Snakemake, Nextflow, CWL or Galaxy pipeline, and collect the references of its tools. |

A link in the Tool Atlas helps you find a tool. It does not prove that two tools
fit scientifically. Entries of the [bio.tools catalogue](docs/cwl-integration.md#the-biotools-reference-toolbox)
describe a tool and cannot run.

## Get started

| | |
| --- | --- |
| **Desktop app** | [Download it for Windows, macOS or Linux](https://bionodulo.com/download) and start it. |
| **Cloud** | [Open the editor](https://cloud.bionodulo.com/build/) and sign in. |
| **AI client** | [Connect ChatGPT, Claude, Codex or Claude Code](https://docs.bionodulo.com/mcp/clients). |
| **From source** | See [below](#run-from-source). |

Most bioinformatics tools have no Windows version. On Windows the desktop app runs
them in a private Linux that it sets up through WSL:
[local execution on Windows](docs/desktop/windows-local-execution.md).

## In your AI client

Connect the client to the remote MCP server and sign in to BioNodulo:

```text
https://bionodulo.com/api/mcp
```

<p align="center">
  <a href="https://docs.bionodulo.com/mcp/clients#chatgpt"><img src="https://img.shields.io/badge/ChatGPT-Connect-0d9488?style=for-the-badge" alt="ChatGPT connection guide" /></a>
  <a href="https://docs.bionodulo.com/mcp/clients#claude"><img src="https://img.shields.io/badge/Claude-Connect-D97757?style=for-the-badge&amp;logo=claude&amp;logoColor=white" alt="Claude connection guide" /></a>
  <a href="https://docs.bionodulo.com/mcp/clients#codex"><img src="https://img.shields.io/badge/Codex-Connect-475569?style=for-the-badge" alt="Codex connection guide" /></a>
  <a href="https://docs.bionodulo.com/mcp/clients#claude-code"><img src="https://img.shields.io/badge/Claude_Code-Connect-7c3aed?style=for-the-badge" alt="Claude Code connection guide" /></a>
</p>

In a client that supports MCP Apps, ask it to "open BioNodulo" and the cloud editor
opens there. The others use the same cloud tools without the embedded editor. Whether it
opens inside a client depends on the client. This connection does not see the files on
your computer, and a run that costs credits needs your approval.

A separate [Claude Desktop extension](mcp/README.md#local-desktop-connection) connects
to a BioNodulo desktop app that runs on the same computer.

## Run from source

You need Python 3.11 or newer and Node.js 24 (see [`.nvmrc`](.nvmrc)). In an activated
Python virtual environment:

```sh
python -m pip install -e .
cd web
npm ci
npm run build
cd ..
python main.py
```

Open `http://localhost:8000`. Without `npm run build` the server has no page to show.
The tools of a workflow are installed when you run it. On Windows a run from source
has only the steps that need no bioconda tool. [Development](docs/development.md)
describes live reload, tests and checks.

## Read on

- [Public documentation](https://docs.bionodulo.com): how to use BioNodulo.
- [Documentation index](docs/README.md): guides for this repository, among them
  [how to write a step](docs/node-authoring.md) and [custom steps](docs/custom-nodes.md).
- [AGENTS.md](AGENTS.md): commands, rules and releases, for people and coding assistants
  who change the code.
- [Desktop app](desktop/README.md), [MCP server](mcp/README.md) and [plugins for AI clients](integrations/README.md).

The website, the public documentation and the cloud infrastructure are in the separate
repository `bionodulo-website`.

## Community

<p align="center">
  <a href="https://discord.gg/baNKVhZq6k"><img src="https://img.shields.io/badge/Discord-Join_the_Community-5865F2?style=for-the-badge&amp;logo=discord&amp;logoColor=white" alt="Join the BioNodulo Discord community" /></a>
  <a href="https://github.com/Classacre/BioNodulo/issues"><img src="https://img.shields.io/badge/GitHub-Report_an_Issue-181717?style=for-the-badge&amp;logo=github&amp;logoColor=white" alt="Report an issue on GitHub" /></a>
</p>

## License

[GNU General Public License v3](LICENSE), except for the two folders of the contract that
the app shares with the website: `contract/` and `bionodulo/contract/` are under the
[MIT License](contract/LICENSE). Tools, datasets, models and services of others keep their
own terms; see [Third-party notices](THIRD_PARTY_NOTICES.md).
