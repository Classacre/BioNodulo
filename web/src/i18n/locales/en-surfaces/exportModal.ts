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
      snakemake: 'Supports FastQC to MultiQC with one root input file. Supply the generated <node>_input key via --config and install the referenced tools before running.',
      nextflow: 'Supports FastQC to MultiQC with one root input file. Supply the generated --<node>_input argument and install the referenced tools before running.',
      cwl: 'Downloads a JSON bundle of workflow and tool files. Unpack it before running. Only five built-in data transforms are supported; other tools are rejected.',
      galaxy: 'Exports a structural Galaxy workflow that requires matching ToolShed tools in your Galaxy installation.',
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
