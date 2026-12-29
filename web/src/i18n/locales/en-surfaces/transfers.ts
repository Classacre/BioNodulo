// The transfers strings that only a transfer itself shows. The module that
// shows them (api/cloudFiles) loads on first use and imports this file, so the
// strings arrive in its chunk. Those of the transfers window are in ../en.ts.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  transfers: {
    hiddenNotUploaded_one: '{{count}} hidden item is not uploaded: {{names}}',
    hiddenNotUploaded_other: '{{count}} hidden items are not uploaded: {{names}}',
    noDownloadLink: 'A download link is unavailable for this file.',
    savedAs: 'Saved in {{path}}',
  },
});
