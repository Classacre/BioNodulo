// The htmlPreview strings. Only surfaces that load on first use show them. The
// modules that show them import this file, so the strings arrive in their
// chunk, before they first render.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  htmlPreview: {
    download: 'Download',
    copyPath: 'Copy path',
    empty: 'This file is empty.',
    folder: 'This is a folder, so it cannot be shown here.',
    notText: 'This file is no text, table or picture, so it cannot be shown here. Download gives you the file.',
    pdf: 'A PDF cannot be shown in this window. Open shows it in a new tab, Download gives you the file.',
    gone: 'This file is no longer where the run left it.',
    notThere: 'This file is no longer in the workspace.',
    notOpened: 'The app does not open this file, because it can hold passwords or its own settings.',
    refused: 'This file lies outside the folders of the app, so it cannot be shown here.',
    failed: 'The file could not be read. Close this window and try again.',
    openInNewTab: 'Open in new tab',
    closeEsc: 'Close (Esc)',
  },
});
