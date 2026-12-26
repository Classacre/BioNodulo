// The batchSampleSheet strings. Only surfaces that load on first use show them. The
// modules that show them import this file, so the strings arrive in their
// chunk, before they first render.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  batchSampleSheet: {
    title: 'Batch run from sample sheet',
    description: 'One run per row. Map columns to node parameters; the rest are ignored. CSV or TSV both work.',
    defaultNamePrefix: 'Sample',
    upload: 'Upload sample sheet',
    runNamePrefixPlaceholder: 'Run name prefix',
    sheetPlaceholder: 'sample,fastq_in,threads\nctrl_01,/data/c1.fastq.gz,8\nctrl_02,/data/c2.fastq.gz,8',
    sheetSummary: '{{rows}}, {{columns}} ({{format}})',
    rowCount_one: '{{count}} row',
    rowCount_other: '{{count}} rows',
    columnCount_one: '{{count}} column',
    columnCount_other: '{{count}} columns',
    columnMapping: 'Column mapping',
    columnFallback: '(column {{index}})',
    emptyCells: 'An empty cell clears the parameter in that row, as emptying its field on the step does. If the step needs a value there, no run is started.',
    emptyWorkflowCells: 'A workflow parameter keeps the value it has in the workflow.',
    severalValues: 'Several values: one per line in the cell, and the cell between double quotes',
    choices: 'Choices: {{options}}',
    extraCell: 'The first row has no such column. Put a cell with a comma in it between double quotes',
    skip: 'Skip',
    useAsRunName: 'Use as run name',
    runName: 'the run name',
    preview: 'Preview ({{shown}} of {{total}})',
    submitting: 'Submitting...',
    queueRuns_one: 'Queue {{count}} run',
    queueRuns_other: 'Queue {{count}} runs',
    paramOptionLabel: '{{node}} -> {{param}}',
    workflowParamOptionLabel: 'Workflow parameter -> {{param}}',
    machine_one: 'Machine for the run: {{machine}}, {{each}} credits per hour.',
    machine_other: 'Machine for each run: {{machine}}, {{each}} credits per hour. If all {{count}} run at once: {{all}} credits per hour.',
    rowPlace: 'Row {{row}} ({{name}}): {{place}}',
    stoppedAt: 'From row {{row}} ({{name}}) on, no run was started: {{reason}}',
    errors: {
      emptySheet: 'Paste or upload a CSV/TSV sample sheet first.',
      noRows: 'Sample sheet has no data rows.',
      noMapping: 'Map at least one column to a node parameter.',
      sameTarget: 'Columns {{columns}} set the same thing: {{target}}. Keep one of them and skip the others.',
      notStarted: 'No run was started. The sheet is kept: fix what the message says and queue the runs again.',
    },
  },
});
