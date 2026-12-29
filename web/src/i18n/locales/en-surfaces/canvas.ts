// The canvas strings that only parts loaded on first use show (a node's log
// window, the workspace file picker, comments on nodes, Convert to subgraph and
// Unpack subgraph, the preview of a result). The modules that show them import this
// file, so the strings arrive in their chunk, before they first render. The
// canvas strings of the start-up path are in ../en.ts.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  canvas: {
    previewAvailable: 'Preview available',
    previewOpen: 'Open {{name}}',
    previewCollapse: 'Collapse preview',
    previewExpand: 'Expand preview',
    previewLoadFailed: 'Could not load preview',
    previewMore: 'There is more: open it to see it',
    previewMoreRows: '+{{count}} more rows',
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
      cloudFolder: 'A cloud run takes a folder as a .tar file. Upload one in the Files panel to choose it here.',
      cloudListCut: 'Your team has more files than this list shows ({{count}} shown).',
      filter: 'Filter',
      listLabel: 'Files',
      listFailed: 'Could not list the files.',
      noMatch: 'No file matches the filter.',
      empty: 'This folder is empty.',
      firstShown_one: 'The first {{shown}} of {{count}} are shown. Type in the filter to narrow the list.',
      firstShown_other: 'The first {{shown}} of {{count}} are shown. Type in the filter to narrow the list.',
    },
    comments: {
      title: 'Comments',
      pinTitle_one: '{{count}} comment',
      pinTitle_other: '{{count}} comments',
      empty: 'No comments yet',
      placeholder: 'Add a comment…',
      send: 'Send',
      resolve: 'Resolve',
      closeAll: 'Close all',
      hide: 'Hide',
      delete: 'Delete',
      pinTitleUnread_one: '{{count}} comment, unread',
      pinTitleUnread_other: '{{count}} comments, unread',
      inside_one: '{{count}} open comment on a step inside. Click to enter the subgraph',
      inside_other: '{{count}} open comments on steps inside. Click to enter the subgraph',
    },
    subgraphSelectionConverted: 'Selection converted to subgraph',
    subgraphUnpacked: 'Subgraph unpacked',
    subgraphUnpackedPortWins_one: '{{count}} link inside it was left out: the subgraph input fed the same step input, and that is the value a run used.',
    subgraphUnpackedPortWins_other: '{{count}} links inside it were left out: a subgraph input fed the same step input, and that is the value a run used.',
    subgraphUnpackedLinksLost_one: '{{count}} link of the subgraph could not be kept: no step inside stood behind it. It came from the folder of the subgraph, or its port led nowhere.',
    subgraphUnpackedLinksLost_other: '{{count}} links of the subgraph could not be kept: no step inside stood behind them. They came from the folder of the subgraph, or their ports led nowhere.',
  },
});
