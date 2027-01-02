// The importModal strings. Only surfaces that load on first use show them. The
// modules that show them import this file, so the strings arrive in their
// chunk, before they first render.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  importModal: {
    title: 'Import workflow',
    formats: {
      json: 'BioNodulo JSON',
      snakemake: 'Snakemake',
      nextflow: 'Nextflow',
      cwl: 'CWL',
      galaxy: 'Galaxy (.ga)',
    },
    placeholders: {
      json: '{\n  "version": "2.0",\n  "nodes": [...],\n  "edges": [...]\n}',
      snakemake: 'rule example:\n    input: "reads.fastq"\n    output: "aligned.bam"\n    shell: "bwa mem ref {input} > {output}"',
      nextflow: 'process align {\n  input: path reads\n  output: path "*.bam"\n  script:\n  "bwa mem ref $reads > out.bam"\n}',
      cwl: 'Paste the workflow.cwl of a BioNodulo export, or choose that file from the unpacked ZIP.\nAn older .cwl-bundle.json opens too.',
      galaxy: '{\n  "a_galaxy_workflow": "true",\n  "steps": {...}\n}',
    },
    uploadHint: 'Paste workflow code above, or upload a file (PNGs with embedded workflow metadata are decoded automatically):',
    sourceLabel: 'Workflow source',
    parsing: 'Parsing...',
    structuralWarningTitle: 'Structural import — review before running',
    errors: {
      parseFormat: 'Could not parse the workflow. Ensure the format is correct.',
      parse: 'Could not parse the workflow.',
      noPngWorkflowTitle: 'No workflow found',
      noPngWorkflowMessage: 'This picture carries no BioNodulo workflow. Export the workflow as Image to get one that does; a program that saves the picture again can remove it.',
      pngReadFailedTitle: 'PNG read failed',
      pngReadFailedMessage: 'Could not read the workflow PNG. Export the workflow again or import the JSON file instead.',
    },
  },
});
