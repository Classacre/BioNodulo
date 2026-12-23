// The canvas strings that only parts loaded on first use show (a node's log
// window, the workspace file picker). The modules that show them import this
// file, so the strings arrive in their chunk, before they first render. The
// canvas strings of the start-up path are in ../en.ts.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  canvas: {
    nodeLogs: {
      count_one: '{{count}} line',
      count_other: '{{count}} lines',
      empty: 'No logs for this node yet. Run the workflow to produce output.',
      outputs: 'Outputs',
      earlierRuns_one: '{{count}} earlier run',
      earlierRuns_other: '{{count}} earlier runs',
    },
    file: {
      pickFileTitle: 'Choose a file',
      pickFolderTitle: 'Choose a folder',
      chooseFolder: 'Use this folder',
      up: 'Up one folder',
      cloudUploads: 'Uploaded files',
      cloudListCut: 'Your team has more files than this list shows ({{count}} shown).',
      filter: 'Filter',
      listLabel: 'Files',
      listFailed: 'Could not list the files.',
      noMatch: 'No file matches the filter.',
      empty: 'This folder is empty.',
      firstShown_one: 'The first {{shown}} of {{count}} are shown. Type in the filter to narrow the list.',
      firstShown_other: 'The first {{shown}} of {{count}} are shown. Type in the filter to narrow the list.',
    },
  },
});
