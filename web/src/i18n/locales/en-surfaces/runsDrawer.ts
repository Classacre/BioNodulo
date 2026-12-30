// The runsDrawer strings that only surfaces loaded on first use show. The
// modules that show them import this file, so the strings arrive in their
// chunk, before they first render. The runsDrawer strings of the start-up path
// are in ../en.ts.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  runsDrawer: {
    closeTitle: 'Close history',
    filterPlaceholder: 'Filter by name or run ID',
    filterLabel: 'Filter runs',
    statusFilterLabel: 'Filter runs by status',
    activeSection: 'Active',
    historySection: 'Earlier',
    empty: 'Runs you start appear here.',
    filters: {
      all: 'All',
      running: 'Running',
      finished: 'Finished',
      failed: 'Failed',
      cancelled: 'Cancelled',
      interrupted: 'Stopped by restart',
    },
    retry: 'Retry',
    retryTitle: 'Repeats this run with the workflow and the settings it had, not with changes made since',
    stop: 'Stop',
    cancel: 'Cancel',
    moreActions: 'More actions for {{name}}',
    menu: {
      openWorkflow: 'Open this workflow in a new tab',
      runAgain: 'Run again',
      compare: 'Compare with another run',
      copyOutputFolder: 'Copy output folder path',
      copyRunId: 'Copy run ID',
      delete: 'Delete run',
    },
    creditsUsed: '{{credits}} credits used',
    verifiedOutputsLabel: 'Verified cloud outputs',
    verifiedOutputs: 'Verified outputs ({{count}})',
    noCommittedOutputs: 'No committed output files.',
    preview: 'Preview',
    previewOutput: 'Preview {{name}}',
    download: 'Download',
    downloadOutput: 'Download {{name}}',
    opening: 'Opening…',
    outputUnavailable: 'This verified output is no longer available for download.',
    outputChanged: 'This output changed. Refresh the run before downloading.',
    downloadFailed: 'Could not download this output.',
    older: {
      show: 'Show older runs',
      loading: 'Loading older runs…',
      added_one: '{{count}} older run added.',
      added_other: '{{count}} older runs added.',
      all: 'Every stored run is listed.',
      failed: 'Older runs could not be read. Try again.',
      filterNote: 'Filter and search cover only the runs listed so far.',
      gone: 'This run is no longer stored.',
      goneCloud: 'This run was started in the cloud. Open the cloud editor from the website: its History panel lists the latest ones.',
      goneUnknown: 'This run is not in the list on this computer. If it was started in the cloud, open the cloud editor from the website: its History panel lists the latest ones.',
    },
  },
});
