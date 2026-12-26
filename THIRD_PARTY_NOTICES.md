# Third-party notices

BioNodulo is distributed under the [GNU General Public License v3](LICENSE).
Components of others keep their own license terms; BioNodulo does not relicense
them.

This page is a summary of what the repository and the installers contain. It is not
a complete list: no list of every package and its license has been generated yet.
Where it names no license, this repository does not record one. See the source that is named.

## Libraries

The application uses open-source libraries, primarily under permissive licenses such
as MIT, BSD, Apache-2.0 and ISC. The complete lists are in the files named here.

| Part | Examples | List |
| --- | --- | --- |
| Backend | FastAPI, Pydantic, Uvicorn, SQLAlchemy, httpx, PyYAML, pycrdt, LiteLLM, pypdf, and Biopython under its own license | `pyproject.toml` |
| Editor | React, React Flow (`@xyflow/react`), dagre, Jotai, i18next, Yjs, Fuse.js, html-to-image, Clerk, the MCP Apps SDK | `web/package.json`, `web/package-lock.json` |
| Desktop shell | Tauri and its Rust crates | `desktop/src-tauri/Cargo.lock` |

The browser reset of the editor (`web/src/styles/reset.css`) is the preflight of Tailwind CSS
3.4.19, under the MIT License. The file holds the full text.

## Programs in the desktop installer

| Program | Source |
| --- | --- |
| Python, from [python-build-standalone](https://github.com/astral-sh/python-build-standalone), and [uv](https://github.com/astral-sh/uv) | `desktop/scripts/prepare-python.mjs` names the versions |
| [cloudflared](https://github.com/cloudflare/cloudflared) | `desktop/scripts/prepare-cloudflared.mjs` names the version |

## Content of others

| Content | Where | Source and terms |
| --- | --- | --- |
| Skill pack of the assistant | `bionodulo/ai/bundled_skills/feynman/` | [Feynman](https://github.com/companion-inc/feynman), Copyright (c) 2026 Companion, Inc., MIT License. The text of the license is in the folder. The content is unmodified |
| Catalogue of tools | `bionodulo/nodes/generated/biotools_catalog.sqlite.gz` | [bio.tools](https://bio.tools), by the bio.tools registry contributors, CC-BY-4.0 |
| Helper scripts of Galaxy wrappers | `bionodulo/nodes/builtin/wrapped_amplicon_trimming_family/assets/`, `bionodulo/nodes/builtin/wrapped_beacon_ucsc_family/assets/` | [galaxyproject/tools-iuc](https://github.com/galaxyproject/tools-iuc), some with corrections. The terms are not recorded here, apart from `print_x_contamination.py`: nf-core/eager, MIT License |
| Three Circos scripts of a Galaxy wrapper, each changed in one place | `bionodulo/nodes/scripts/`, the files that begin with `circos_` | The Galaxy wrapper for Circos. The terms are not recorded here |
| Data sets of the templates | `data/`, `templates/data/` | The table below. The terms are not recorded here |

| Data | Source |
| --- | --- |
| `data/glori/` | Gene Expression Omnibus, sample GSM6432590 |
| `data/openvaccine/` | The OpenVaccine data set on RNA degradation, `RYOS_FULL_23Jul2021.json` |
| `data/constructs.tsv`, `data/samples.csv` | The repository `barnalab/persist`, for the GEO series GSE173083 |
| The sequences in `data/` | NCBI records U55762, NM_000207, NM_002187, NM_000378, M15077 and NC_045512 |
| `data/hsapiens_codon_usage.tsv` | The Codon Usage Database of the Kazusa DNA Research Institute |

`templates/data/accession_manifest.tsv` and `templates/data/verified_inputs_manifest.tsv` record
version, date and checksum of these files where they are known.

## What the app fetches

These are not in the installer. They come from their own servers, under their own terms:

- the Python packages of the backend, when the desktop app starts for the first time;
- Pixi, and the tools of a workflow, when a run needs them;
- an Ubuntu image, for local execution on Windows;
- the fonts Inter and JetBrains Mono, from Google Fonts, when the editor opens;
- programs that a step downloads from their maker, for example LinearDesign, whose license does
  not permit others to distribute it.

## Tools of the workflows

A step starts a program of others, mostly from conda-forge and bioconda. These programs
are independent of BioNodulo, and BioNodulo grants no rights to them. Their terms can
include the GPL and other copyleft licenses, terms of a vendor, limits to academic use,
citation, and terms of a data set. Among those that need attention:

- FastQC, MultiQC, BWA, Bowtie2, STAR, SPAdes and R are under versions of the GPL.
- Cell Ranger and other programs of a vendor are not supplied by BioNodulo. Bring your own
  copy and license.
- Packages of R, Bioconductor and conda have terms of their own, some with a duty to cite or to
  offer the source.
