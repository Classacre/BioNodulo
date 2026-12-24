// The workspace strings. Only surfaces that load on first use show them. The
// modules that show them import this file, so the strings arrive in their
// chunk, before they first render.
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
    cloudFileTitle: 'Drag onto the canvas to use as an input file; double-click to download',
    cloudEmpty: 'No cloud files yet.',
    cloudListError: 'Could not list cloud files.',
    cloudListCut: 'Your team has more files than this list shows ({{count}} shown). Files are listed by storage key, so a file you are looking for may be missing here; it can still be used where it is already in a workflow.',
    uploadBlocked: 'This window could not send the file. Put it into the workspace folder, then right-click it under Local and choose Send to cloud.',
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
    pastedFileAdded: 'Pasted file added',
    fileDropped: 'File dropped',
    missingInputFileForPaste: 'No input_file node registered; cannot wire pasted file',
    couldNotUploadPastedFile: 'Could not upload pasted file',
    uploadResponseMissingPath: 'Upload response missing path',
    missingInputFileForDrop: 'No input_file node registered; cannot create node for dropped file',
    fileTypeFallback: 'file',
  },
});
