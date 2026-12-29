// The runDetail strings that only surfaces loaded on first use show. The
// modules that show them import this file, so the strings arrive in their
// chunk, before they first render. The runDetail strings of the start-up path
// are in ../en.ts.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  runDetail: {
    noNodes: 'This run has no node plan.',
    loading: 'Loading this run…',
    nodesLabel: 'Nodes in execution order',
    copyReason: 'Copy reason',
    showNode: 'Show node',
    showNodeTitle: 'Select {{node}} on the canvas',
    openWorkflowToLocate: 'Open this workflow to locate the node',
    viewLog: 'View log',
    viewLogTitle: 'Show the log of {{node}} in the console',
    bypassPassed: 'Passed on: {{pairs}}',
    bypassNothing: 'Passed nothing on.',
    bypassNothingBecause: 'Passed nothing on: {{reason}}',
    bypassEmpty: 'Left empty: {{outputs}}',
    warningsLabel: 'Mute and bypass warnings',
    missingLabel: 'Steps that ran without a result',
    itsOutputs: 'its outputs',
    warningMuted: '{{node}} is muted, so {{outputs}} carried nothing.',
    warningBypassed: '{{node}} was bypassed and left {{outputs}} empty.',
    warningEmptied: '{{node}} left {{outputs}} empty.',
    warningSkipped: 'Skipped because of it: {{nodes}}.',
    outputsLabel: 'Outputs of this run',
    outputFolder: 'Output folder',
    noOutputFolder: 'This run has no output folder yet.',
    showInFolder: 'Show the output folder in the file manager',
    showInFolderFailed: 'Could not show the folder',
    loadFailed: 'Could not load the details of this run.',
  },
});
