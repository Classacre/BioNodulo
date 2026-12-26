# Workflow portability

The JSON workflow file is the format BioNodulo saves in, and it loses nothing. An
exported picture carries the whole workflow too: drop it on the canvas to open it.
The other formats are for other programs and hold only a part of what BioNodulo can
do. When a step, port, link or setting cannot be expressed there, the export is
refused and names it. JSON keeps every step.

**Export** offers Image, JSON, Snakemake, Nextflow, CWL, Galaxy and References, which
collects the citations of the steps as RIS, BibTeX or CSV. **Import** takes `.json`,
`.smk` or a `Snakefile`, `.nf`, `.cwl`, `.cwl-bundle.json` and `.ga` files, and an
exported picture (`web/src/features/workflow/readWorkflowFile.ts`).

| Format | Exported form | What can be exported | Import |
| --- | --- | --- | --- |
| Snakemake | `.smk` / Snakefile | FastQC `reads → report_dir` and MultiQC `reports → report, data_dir`, with one root read file and their simple options. Files with FastQC adapters, contaminants or limits are refused | An unchanged BioNodulo export gives the original workflow. A simple file from elsewhere gives a draft |
| Nextflow | `.nf` / DSL2 script | The same, with one incoming link for each step | The same |
| CWL | `.cwl-bundle.json` with `workflow.cwl`, `tools/*.cwl` and a manifest | `extract_columns`, `filter_rows`, `merge_tables`, `normalize_data` and `replace_text`, run by BioNodulo's own Python runner. A step id holds only letters, digits, `_`, `-` and `.`, and begins with a letter or `_` | An unchanged bundle gives the original workflow. JSON CWL from elsewhere gives a draft. YAML CWL is refused |
| Galaxy | `.ga` JSON | The graph of steps that have a counterpart in the Galaxy Tool Shed (`_GALAXY_TOOLS` in `bionodulo/converter/galaxy_converter.py`). The file names fixed older versions of these tools, such as FastQC 0.74 and MultiQC 1.11, and Galaxy asks for exactly those | An unchanged BioNodulo export gives the original workflow. A file from elsewhere gives a draft |

WDL is not supported. A draft from a foreign file contains `generic_command` steps
and comes with a warning. Look at every tool and input and map them before you run
it.

## Running an export

Snakemake and Nextflow need the real tools on the computer that runs them, or a
container or Conda environment you set up. Each root input is called after the id of
its step, followed by `_input`; look into the file for the exact name. With a FastQC
step whose id is `qc`:

```sh
snakemake --snakefile Snakefile --cores 1 --config qc_input=sample.fastq
nextflow run main.nf --qc_input sample.fastq
```

The CWL export is one JSON file that holds several files, not a `.cwl` file. Unpack
its entries into one folder and run `cwltool --no-container workflow.cwl job.json`.
The five steps call `python -m bionodulo.converter.cwl_node_runner`, so that Python
needs BioNodulo installed. A file input is given by the CWL job or by a link; a path
that is typed into the step is refused. Links into simple settings are refused too:
only files can be linked. A single `workflow.cwl` from elsewhere needs its
`tools/*.cwl` beside it.

## Going there and back

Each export carries a mark with the original workflow and a checksum. Imported
unchanged, it gives back the ids, ports, settings, positions, notes and links as they
were. After an edit of the file the mark no longer fits, and the import fails instead
of bringing back an old graph (`bionodulo/converter/roundtrip.py`). The mark is a check
for this way there and back. It is no signature, and it says nothing about files from
other programs.

See the [Snakemake documentation](https://snakemake.readthedocs.io/), the [Nextflow
process reference](https://www.nextflow.io/docs/latest/process.html) and the [CWL v1.2
specification](https://www.commonwl.org/v1.2/) for the formats.
