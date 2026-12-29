// The strings of the file editor. The window that shows files brings them with
// the button that opens the editor.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  fileEditor: {
    edit: 'Edit',
    redo: 'Redo',
    saveCopy: 'Save a copy',
    keepEditing: 'Keep editing',
    addRow: 'Add row',
    deleteRow: 'Delete row',
    cell: 'Row {{row}}, {{column}}',
    page: 'Page of {{name}}',
    tableHint: 'Double-click a cell or press Enter to change it. Alt+Enter makes a new line in a cell.',
    tabHint: 'Tab indents. Press Escape to leave the text.',
    copiedTo: 'Saved as {{place}}. Drag it from Files onto the canvas to use it in a step.',
    copiedToCloud: 'Saved as {{place}} in the cloud files of your team. Drag it from Files onto the canvas to use it in a step.',
    tooLarge: 'Only files up to 5 MB can be edited here.',
    notKept: 'This file holds characters that the editor cannot write back unchanged, so it cannot be edited here.',
    notLoaded: 'The editor could not be loaded. Reload the page and try again.',
    noStorage: 'The cloud storage gave no answer. Check your connection and try again.',
    copyOnly: {
      run: 'This file belongs to a run, and the files of a run stay as they are. Your changes are saved as a copy.',
      cloud: 'Files in the cloud stay as they are. Your changes are saved as a copy.',
    },
    refused: {
      value: 'This format cannot hold a tab or a line break in a cell.',
      rows: 'This cannot be done in the table: other rows would then be read differently, for example because of a quotation mark without its pair. Raw shows the text of the file.',
    },
    unsaved: {
      title: 'Save your changes?',
      message: 'Your changes to {{name}} are not saved.',
      discard: 'Discard changes',
    },
    broken: {
      title: 'This is not valid JSON',
      message: 'Line {{line}}, character {{column}}: {{reason}}',
      save: 'Save anyway',
    },
    encoding: {
      title: 'Save as UTF-8?',
      message: 'This file has an older encoding of Windows, which has no “{{letter}}”. As UTF-8 it can hold every character, but an old program may show accents wrongly.',
      save: 'Save as UTF-8',
    },
    changed: {
      title: 'The file changed meanwhile',
      message: 'Something else changed {{name}} after you opened it. Take the new version and lose your changes, overwrite it with yours, or save yours as a copy.',
      take: 'Take the new version',
      overwrite: 'Overwrite',
    },
    gone: {
      title: 'The file is gone',
      message: '{{name}} was moved or deleted after you opened it.',
      save: 'Save it again',
    },
    failed: {
      title: 'The file was not saved',
    },
  },
});
