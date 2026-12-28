# Third-party notices

BioNodulo is distributed under the [GNU General Public License v3](LICENSE), except for
`contract/` and `bionodulo/contract/`, which are under the [MIT License](contract/LICENSE).
Components of others keep their own license terms; BioNodulo does not relicense
them.

This page names what the repository, the desktop installers and the cloud images contain
from others: the source, the copyright line and the terms. The texts of the licenses are in
`bionodulo/licenses/`, and its [README](bionodulo/licenses/README.md) says where each one was read.
Every installer and both cloud images carry this page and that folder. What is not cleared yet is
under [Not settled](#not-settled).

## Libraries

| Part | Examples | Licenses and copyright lines |
| --- | --- | --- |
| Editor | React, React Flow (`@xyflow/react`), dagre, Jotai, i18next, Yjs, Fuse.js, html-to-image, Clerk, the MCP Apps SDK | `web/dist/third-party-licenses.md`, written by every build of the editor. It is part of the installer and of the hosted editor |
| Desktop program | Tauri and the other Rust packages | `bionodulo/licenses/rust.md`, written when an installer is built and part of the installer |
| System libraries of the Linux AppImage | WebKitGTK, GTK, GLib, GStreamer and what those open with them | `APPIMAGE_CONTENTS.md`, written by `desktop/scripts/appimage-contents.mjs` when the AppImage is built and part of it. It names every library with the package it came from, its version, its license and the address of its source code |
| Backend | FastAPI, Pydantic, Uvicorn, SQLAlchemy, httpx, PyYAML, pycrdt, LiteLLM, pypdf, and Biopython under its own license | Not in the installer: the app fetches the packages that `pyproject.toml` names when it starts for the first time. A package brings its license in the folder `*.dist-info` of the environment |

These Rust packages are under the Mozilla Public License 2.0 (https://mozilla.org/MPL/2.0/) and unmodified:
cssparser 0.36.0, cssparser-macros 0.6.1, dtoa-short 0.3.5, option-ext 0.2.0 and selectors 0.36.1. The source code of each
is at `https://crates.io/crates/<name>/<version>`. webpki-roots 1.0.8 is under the Community Data License Agreement -
Permissive - Version 2.0. Some packages do not bring the text of their license; `bionodulo/licenses/rust/` and
`bionodulo/licenses/editor/` hold those texts, and the builds put them into the lists.

The browser reset of the editor (`web/src/styles/reset.css`) is the preflight of Tailwind CSS
3.4.19, under the MIT License. The file holds the full text.

The cloud images also hold packages from PyPI and conda-forge. Each image names them in `PACKAGES.txt` beside its `LICENSE`
(`/app` in the worker, `/var/task` in the editor image); images built before 2026-12-27 have no such list. The packages keep
the license files their makers put into them.

## Programs in the desktop installer

| Program | Source | Copyright and terms |
| --- | --- | --- |
| Python 3.12.16 | [python-build-standalone](https://github.com/astral-sh/python-build-standalone) 20261215, fetched by `desktop/scripts/prepare-python.mjs` | Python Software Foundation License 2; the text is in the folder of Python. The libraries inside are in the next table |
| uv 0.13.17 | [astral-sh/uv](https://github.com/astral-sh/uv), fetched by `desktop/scripts/prepare-python.mjs` | Copyright (c) 2025-2026 Astral Software Inc., Copyright (c) 2026 OpenAI. Used under the MIT License, `bionodulo/licenses/uv.txt` |
| cloudflared 2026.12.2, on macOS 2024.12.2 | [cloudflare/cloudflared](https://github.com/cloudflare/cloudflared), unmodified, fetched by `desktop/scripts/prepare-cloudflared.mjs` | By Cloudflare. Apache License 2.0, `bionodulo/licenses/apache-2.0.txt` |
| Tauri, in the desktop program and the Windows installer | [tauri-apps/tauri](https://github.com/tauri-apps/tauri). `desktop/src-tauri/windows/English.nsh` is Tauri's file with two strings changed | Copyright (c) 2017 - Present Tauri Apps Contributors. MIT License, `bionodulo/licenses/tauri.txt` |
| The loader of the Microsoft Edge WebView2 SDK 1.0.3650.58, in the Windows program | [Microsoft.Web.WebView2](https://www.nuget.org/packages/Microsoft.Web.WebView2/1.0.3650.58), linked through [webview2-com](https://github.com/wravery/webview2-rs) | Copyright (C) Microsoft Corporation. All rights reserved. `bionodulo/licenses/webview2-sdk.txt`. webview2-com: Copyright (c) 2021 Bill Avery, MIT License, `bionodulo/licenses/webview2-com.txt` |

Python contains these libraries. The texts are in `bionodulo/licenses/python/`:

| Library | Systems | Copyright and terms |
| --- | --- | --- |
| OpenSSL 3.5.10 | all | Copyright (c) 1998-2026 The OpenSSL Project Authors, Copyright (c) 1995-1998 Eric A. Young, Tim J. Hudson. Apache License 2.0, `openssl-3.txt` |
| libffi 3.8.3 | all | Copyright (c) 1996-2019 Anthony Green, Red Hat, Inc and others. MIT License, `libffi.txt` |
| expat 2.11.0 | all | Copyright (c) 1998-2000 Thai Open Source Software Center Ltd and Clark Cooper, Copyright (c) 2001-2022 Expat maintainers. MIT License, `expat.txt` |
| bzip2 1.0.8 | all | Copyright (C) 1996-2010 Julian R Seward. bzip2 license, `bzip2.txt` |
| mpdecimal 4.0.0 | all | Copyright (c) 2008-2020 Stefan Krah. BSD-2-Clause, `mpdecimal.txt` |
| SQLite | all | Public domain, `sqlite.txt` |
| liblzma of XZ Utils 5.8.5 | all | Copyright (C) The XZ Utils authors and contributors. 0BSD, `liblzma.txt` |
| zlib | Windows, Linux | (C) 1995-2026 Jean-loup Gailly and Mark Adler. zlib license, `zlib.txt` |
| libuuid 1.0.3 | Linux, macOS | Copyright (C) 1996, 1997 Theodore Ts'o. BSD-3-Clause, `libuuid.txt` |
| ncurses 6.5 | Linux | Copyright 2018-2020,2021 Thomas E. Dickey, Copyright 1998-2017,2018 Free Software Foundation, Inc. X11 license, `ncurses.txt` |
| libedit 20260512-3.1 | Linux | Copyright (c) 1992, 1993 The Regents of the University of California. BSD-3-Clause, `libedit.txt` |

## Scripts, texts and pictures of others

| Content | Where | Source, copyright and terms |
| --- | --- | --- |
| Scripts of Galaxy wrappers, unchanged | `brew3r.r_script.R`, `heinz_bum.R`, `heinz_scoring.py`, `heinz_visualization.py`, `manhattan.R`, `print_x_contamination.py`, in the `assets` folders of `bionodulo/nodes/builtin/wrapped_amplicon_trimming_family/` and `bionodulo/nodes/builtin/wrapped_beacon_ucsc_family/` | [galaxyproject/tools-iuc](https://github.com/galaxyproject/tools-iuc). Copyright (c) 2014 galaxy-iuc. MIT License, `bionodulo/licenses/tools-iuc.txt`. The Heinz scripts are by Chao (Cico) Zhang |
| Scripts of Galaxy wrappers, changed by BioNodulo | `aldex2.R` and `ancombc.R` in the same folders; `circos_alignments_to_links.py`, `circos_wiggle_to_scatter.py`, `circos_wiggle_to_stacked.py`, `infer_stasis_clusters.py`, `ivar_complete_mask.py` and `ivar_variants_to_vcf.py` in `bionodulo/nodes/scripts/` | As above |
| Script text of Galaxy wrappers inside steps, changed by BioNodulo | The steps for Circos, annotateMyIDs, ampvis2, anndata, ampliCan and CAT, and some descriptions of steps | As above |
| The contamination script of nf-core/eager | `print_x_contamination.py` | Written by Thiseas C. Lamnidis for [nf-core/eager](https://github.com/nf-core/eager). Copyright (c) The nf-core/eager community. MIT License, `bionodulo/licenses/nf-core-eager.txt` |
| The iVar conversion of nf-core/viralrecon | `ivar_variants_to_vcf.py`, rewritten by BioNodulo | [nf-core/viralrecon](https://github.com/nf-core/viralrecon). Copyright (c) Sarai Varona and Sara Monzon. MIT License, `bionodulo/licenses/nf-core-viralrecon.txt` |
| The R script of the annotateMyIDs step | Inside the step | Follows [markdunning/galaxy-annotateMyIDs](https://github.com/markdunning/galaxy-annotateMyIDs). Copyright (c) 2017 Mark Dunning. MIT License, `bionodulo/licenses/annotatemyids.txt` |
| Two functions in the script of the ESMFold step, shortened | Inside the step | The [ESMFold inference script](https://github.com/facebookresearch/esm/blob/0b59d87ebef95948c735b1f7aad463dc6dfa991b/scripts/esmfold_inference.py) of facebookresearch/esm. Copyright (c) Facebook, Inc. and its affiliates. MIT License, `bionodulo/licenses/esm.txt` |
| The settings of the Circos table viewer step, changed by BioNodulo | `bionodulo/nodes/builtin/sequence_visualization_family/circos_config.py` | The Circos tools by Martin Krzywinski (https://circos.ca), through the Galaxy wrapper. GNU General Public License v3, see [LICENSE](LICENSE) |
| Help texts of programs, some changed | The steps of csvtk, seqkit, taxonkit, unikmer and vcflib, which are generated from the help pages of these programs | MIT License. [csvtk](https://github.com/shenwei356/csvtk) and [seqkit](https://github.com/shenwei356/seqkit): Copyright © 2016-2019 Wei Shen, 2019 Oxford Nanopore Technologies, `bionodulo/licenses/csvtk.txt` and `bionodulo/licenses/seqkit.txt`. [taxonkit](https://github.com/shenwei356/taxonkit): Copyright © 2016-2021 Wei Shen, `bionodulo/licenses/taxonkit.txt`. [unikmer](https://github.com/shenwei356/unikmer): Copyright (c) 2018-2019 Wei Shen, `bionodulo/licenses/unikmer.txt`. [vcflib](https://github.com/vcflib/vcflib): Copyright (c) 2012-2022 Erik Garrison, `bionodulo/licenses/vcflib.txt` |
| Help texts of SeqFu, some changed | The steps of SeqFu | [SeqFu](https://github.com/telatin/seqfu2) 1.28.0. GNU General Public License v3, see [LICENSE](LICENSE) |
| Texts of EMBOSS, some changed | The EMBOSS steps, which are generated from its parameter files | [EMBOSS](https://emboss.sourceforge.net) 6.6.0. EMBOSS applications are released under the GNU General Public License, version 2 or later |
| Terms of the EDAM ontology | Descriptions of steps, and the bio.tools catalogue | [EDAM](https://edamontology.org), by the EDAM contributors, licensed under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) |
| Skill pack of the assistant, unmodified | `bionodulo/ai/bundled_skills/feynman/` | [Feynman](https://github.com/companion-inc/feynman), Copyright (c) 2026 Companion, Inc. MIT License; the text is in the folder |
| Most icons of the editor, some changed | `web/src/components/ui/Icon.tsx` | [Lucide](https://lucide.dev), Copyright (c) 2026 Lucide Icons and Contributors, ISC License; [Feather](https://feathericons.com), Copyright (c) 2013-present Cole Bemis, MIT License. Both texts: `bionodulo/licenses/lucide.txt` |
| The two fonts of the editor, unmodified | `web/src/assets/fonts/inter-latin.woff2`, `web/src/assets/fonts/inter-latin-ext.woff2`, `web/src/assets/fonts/jetbrains-mono-latin.woff2`, `web/src/assets/fonts/jetbrains-mono-latin-ext.woff2`, declared in `web/src/styles/reset.css` | [Inter](https://github.com/rsms/inter), Copyright 2020 The Inter Project Authors (https://github.com/rsms/inter); [JetBrains Mono](https://github.com/JetBrains/JetBrainsMono), Copyright 2020 The JetBrains Mono Project Authors (https://github.com/JetBrains/JetBrainsMono). Both under the [SIL Open Font License, Version 1.1](https://openfontlicense.org), `bionodulo/licenses/fonts/inter.txt` and `bionodulo/licenses/fonts/jetbrains-mono.txt`. The files are the Latin subsets Google Fonts serves; the fonts are passed on with the app and are not sold on their own, and their reserved names are not used |
| The letters in the PNG pictures of the chart steps | `bionodulo/nodes/builtin/visualization_family/chart_letters.py`: Latin, Greek and Cyrillic letters and some signs, drawn once as black and white dots by `scripts/gen_chart_letters.py`. The font itself is not in the repository | [DejaVu Sans](https://dejavu-fonts.github.io) 2.37. Copyright (c) 2003 by Bitstream, Inc. All Rights Reserved. Bitstream Vera is a trademark of Bitstream, Inc. Copyright (c) 2006 by Tavmjong Bah. All Rights Reserved. The changes of DejaVu are in the public domain. Bitstream Vera and Arev licenses, `bionodulo/licenses/fonts/dejavu.txt` |
| Address and public login of the UCSC database | `ucsc_db_connection.conf` | Published by the [UCSC Genome Browser](https://genome.ucsc.edu/goldenPath/help/mysql.html) for everybody. UCSC asks for no license for it and does not permit excessive use by programs |

These helper scripts are BioNodulo's own: `beacon2_findings_to_json.py`, `canonicalize_vcf2bff.py`,
`check_beacon_records.py`, `check_phenopacket.pl`, `dss_dmr.R`, `pangenome_gene_plot.py`, `pangenome_stats_summary.py`,
`tximport_salmon.R` and `tximport_stringtie.R`.

## Data of others

| Data | Source, copyright and terms |
| --- | --- |
| `bionodulo/nodes/generated/biotools_catalog.sqlite.gz` | Content of the [bio.tools](https://bio.tools) registry, by the bio.tools contributors, snapshot of 2026-09-24, licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Changed by BioNodulo: 34,248 records converted into a compressed SQLite database, with identifiers, search text and status fields added. bio.tools does not endorse BioNodulo |
| `data/openvaccine/RYOS_FULL_23Jul2021.json` | [KaggleOpenVaccine](https://github.com/eternagame/KaggleOpenVaccine), unpacked and otherwise unmodified. Copyright (c) 2020,2021 The Board of Trustees of the Leland Stanford Junior University. MIT License, `bionodulo/licenses/openvaccine.txt`. Wayment-Steele et al., Nature Machine Intelligence 2022, doi:10.1038/s42256-022-00571-8 |
| `data/glori/` | Gene Expression Omnibus, sample GSM6432590 of series GSE210563, by the Yi Lab, Peking University (PMID 36302990). NCBI itself places no restrictions on the use or distribution of the data |
| `data/egfp_u55762.fasta`, `data/insulin_nm000207.fasta`, `data/il12b_nm002187.fasta`, `data/luc_m15077.fasta`, `data/rbd_nc045512_22517_23185.fasta`, `data/wt1_nm000378.fasta` | NCBI records U55762, NM_000207, NM_002187, M15077, NC_045512 and NM_000378, with headers by BioNodulo. NCBI places no restrictions on the use or distribution of GenBank data |
| `templates/data/mirna_seeds_hsa_top20.tsv` | Names and seeds after [miRBase](https://mirbase.org), public domain |
| `data/hsapiens_codon_usage.tsv` | Counted by BioNodulo from the [Consensus CDS](https://www.ncbi.nlm.nih.gov/projects/CCDS/CcdsBrowse.cgi) nucleotide set of NCBI, release 24 for GRCh38.p14 (`CCDS_nucleotide.20221027.fna.gz`, 35,572 coding sequences). NCBI itself places no restrictions on the use or distribution of the data. Pujar et al., Nucleic Acids Research 2018, doi:10.1093/nar/gkx1031 |

These example data are BioNodulo's own: `templates/data/smoke/`, `templates/data/deseq2_gene_sets.json` and
`templates/data/deseq2_airway_example_gene_sets.json`. `templates/data/accession_manifest.tsv` and
`templates/data/verified_inputs_manifest.tsv` record version, date and checksum of the data where they are known.

## Not settled

- **OpenVaccine data**: the file is the one of the GitHub repository under the MIT License; the Kaggle page of the same
  contest allows no commercial use and no passing on.
- **React Flow**: the MIT License sets no limit here, but its makers ask that only subscribers hide their label, and the
  editor hides it.

## What the app fetches

These are not in the installer. They come from their own servers, under their own terms:

- the Python packages of the backend, when the desktop app starts for the first time. LiteLLM brings the package
  `regex`, and the Free Software Foundation calls one of its two licenses (CNRI-Python) incompatible with the GPL;
- the Microsoft Edge WebView2 Runtime, from Microsoft, when Windows does not have it;
- Pixi, and the tools of a workflow, when a run needs them;
- an Ubuntu image, for local execution on Windows;
- the two PERSIST tables of the ROBUST Designer template (the construct panel and the sample sheet), from the repository
  [barnalab/persist](https://github.com/barnalab/persist) for the GEO series GSE173083, when a run needs them. That
  repository names no license, so the app does not pass the files on;
- example data of the templates, from the servers of their publishers (`bionodulo/manager/example_data.py` names each address).
  The airway example comes from [bioconnector/workshops](https://github.com/bioconnector/workshops) under CC BY-NC-SA 4.0, which
  does not permit commercial use;
- programs that a step downloads from their maker, for example LinearDesign, whose license does
  not permit others to distribute it.

Sharing a session from the desktop app goes through a quick tunnel of Cloudflare. Cloudflare offers these for testing and
development and does not guarantee that they work.

## Tools of the workflows

A step starts a program of others, mostly from conda-forge and bioconda. These programs
are independent of BioNodulo, and BioNodulo grants no rights to them. Their terms can
include the GPL and other copyleft licenses, terms of a vendor, limits to academic use,
citation, and terms of a data set. Among those that need attention:

- FastQC, MultiQC, BWA, Bowtie2, STAR, SPAdes and R are under versions of the GPL.
- CRISPResso2, which the CRISPR template uses, is licensed by The General Hospital Corporation
  [for non-commercial research or academic purposes only](https://raw.githubusercontent.com/pinellolab/CRISPResso2/v2.3.4/LICENSE.txt). The
  cloud of BioNodulo is paid for, so it refuses a run that holds that step and says so before anything is charged; on
  your own computer the license is yours and the step runs as before.
- Cell Ranger and other programs of a vendor are not supplied by BioNodulo. Bring your own
  copy and license.
- Packages of R, Bioconductor and conda have terms of their own, some with a duty to cite or to
  offer the source.
