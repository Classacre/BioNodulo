// The htmlPreview strings. Only surfaces that load on first use show them. The
// modules that show them import this file, so the strings arrive in their
// chunk, before they first render.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  htmlPreview: {
    downloadHtml: 'Download HTML',
    saveFile: 'Save this file',
    copyPath: 'Copy path',
    rows_one: '{{shown}} row',
    rows_other: '{{shown}} rows',
    firstRows_one: 'The first row. Save gives the whole file.',
    firstRows_other: 'The first {{shown}} rows. Save gives the whole file.',
    firstRowsOf_one: 'The first row of {{total}}. Save gives the whole file.',
    firstRowsOf_other: 'The first {{shown}} of {{total}} rows. Save gives the whole file.',
    firstPart: 'The start of the file. Save gives the whole file.',
    empty: 'This file is empty.',
    folder: 'This is a folder, so it cannot be shown here.',
    notText: 'This file is no text, table or picture, so it cannot be shown here. Save gives you the file.',
    pdf: 'A PDF cannot be shown in this window. Open shows it in a new tab, Save gives you the file.',
    gone: 'This file is no longer where the run left it.',
    refused: 'This file lies outside the folders of the app, so it cannot be shown here.',
    failed: 'The file could not be read. Close this window and try again.',
    openInNewTab: 'Open in new tab',
    closeEsc: 'Close (Esc)',
  },
});
