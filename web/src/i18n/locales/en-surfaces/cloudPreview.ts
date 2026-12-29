// The cloudPreview strings that only surfaces loaded on first use show. The
// modules that show them import this file, so the strings arrive in their
// chunk, before they first render. The cloudPreview strings of the start-up path
// are in ../en.ts.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  cloudPreview: {
    dialogLabel: 'Verified cloud output preview',
    runLabel: 'Run {{id}}',
    download: 'Download',
    close: 'Close',
    closeLabel: 'Close cloud preview',
    loading: 'Loading verified output…',
    htmlNotice: 'External assets and interactive scripts are disabled in this preview. Download the complete report when needed.',
    outputTooLarge: 'This output exceeds the 2 MiB preview limit. Download it to view the complete file.',
    sizeMismatch: 'The preview does not match the verified output size.',
    previewFailed: 'Could not preview this output. Download it instead.',
    outputUnavailable: 'This verified output is no longer available.',
    outputChanged: 'This output changed. Refresh the run before downloading.',
    downloadUnavailable: 'Download unavailable.',
  },
});
