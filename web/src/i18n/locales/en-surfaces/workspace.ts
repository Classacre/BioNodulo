// The workspace strings that only surfaces loaded on first use show. The
// modules that show them import this file, so the strings arrive in their
// chunk, before they first render. The workspace strings of the start-up path
// are in ../en.ts.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  workspace: {
    title: 'Files',
    tabLocal: 'Local',
    tabCloud: 'Cloud',
    sendToCloud: 'Send to cloud',
    sendToCloudError: 'Could not send this file to the cloud.',
    download: 'Download',
    cloudHint: 'Right-click a file to download.',
    cloudEmpty: 'No cloud files yet.',
    cloudListError: 'Could not list cloud files.',
    listError: 'Could not list workspace files.',
    rootLabel: 'Workspace Root',
    openSettings: 'Open settings',
    goUp: 'Go up',
    selectedCount_one: '{{count}} selected',
    selectedCount_other: '{{count}} items selected',
    emptyDirectory: 'No files in this directory',
    directoryOpenTitle: 'Double-click to open',
    workflowFileTitle: 'Double-click to preview, drag to canvas to import',
    inputFileTitle: 'Double-click to preview, drag to canvas to add as input',
    fileLoadError: 'Error loading file: {{status}}',
    invalidWorkflowJson: 'Invalid workflow JSON',
    loadAsWorkflow: 'Load as Workflow',
    sizeBytes: '{{size}} B',
    sizeKB: '{{size}} KB',
    sizeMB: '{{size}} MB',
    sizeGB: '{{size}} GB',
  },
});
