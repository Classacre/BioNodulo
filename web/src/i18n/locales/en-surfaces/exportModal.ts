// The exportModal strings. Only surfaces that load on first use show them. The
// modules that show them import this file, so the strings arrive in their
// chunk, before they first render.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  exportModal: {
    title: 'Export workflow',
    formats: {
      image: 'Image',
      json: 'JSON',
      snakemake: 'Snakemake',
      nextflow: 'Nextflow',
      cwl: 'CWL',
      galaxy: 'Galaxy',
      references: 'References',
    },
    formatsLabel: 'File format',
    formatHelp: {
      image: 'A PNG picture of the workflow that carries the whole workflow inside it: drop it on the canvas or import it to open the workflow again. Passwords and keys are left out, and whoever opens it is asked for them again.',
      json: 'The workflow as BioNodulo stores it. Import opens it again. Passwords and keys are left out: they read *** and are asked for again.',
      snakemake: 'A Snakemake pipeline of the whole workflow, as a ZIP: one rule for each step, the packages of its tools, and a README that says how to start it.',
      nextflow: 'A Nextflow pipeline of the whole workflow, as a ZIP: one process for each step, the packages of its tools, and a README that says how to start it.',
      cwl: 'The whole workflow in the Common Workflow Language, as a ZIP: one tool for each step, the packages it needs, and a README that says how to start it.',
      galaxy: 'The whole workflow for a Galaxy server of your own or of your lab, as a ZIP: the workflow, a tool file for each step, and a README. A public server such as usegalaxy.org cannot run it, as it accepts no tool files.',
    },
    transparentBackground: 'Transparent background',
    resolution: 'Resolution',
    pictureSize: '{{width}} × {{height}} pixels',
    generating: 'Generating...',
    defaultFilename: 'workflow',
    archiveFilename: 'workflows',
    thumbnailAlt: 'Workflow thumbnail preview',
    thumbnailRenderFailed: 'Could not render the workflow thumbnail',
    pngMetadataEmbedFailed: 'Could not embed workflow metadata in the PNG',
    download: 'Download {{extension}}',
    contentLabel: 'Content of the {{extension}} file',
    fileInZip: 'File in the ZIP',
    fileContentLabel: 'Content of {{path}}',
    copyToClipboard: 'Copy to Clipboard',
    savedWithoutPasswords: 'Passwords and keys were left out of the file. The tab keeps them.',
    closedWithoutPasswords: 'Passwords and keys were left out of the file. Enter them again when you open it.',
    references: {
      formatLabel: 'Reference format',
      formatRis: 'RIS',
      formatBibtex: 'BibTeX',
      formatCsv: 'CSV',
      description: 'Collect the citations attached to the nodes in this workflow into a bibliography file.',
      empty: 'No references found: none of the nodes in this workflow declares citation metadata.',
    },
  },
});
