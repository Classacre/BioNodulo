// The fileDrop strings: what the canvas says about files dropped on it. Only
// code that loads on first use shows them. The module that shows them imports
// this file, so the strings arrive in its chunk, before they first render.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  fileDrop: {
    hint: 'Drop to open the workflow',
    opened_one: 'Workflow opened',
    opened_other: '{{count}} workflows opened',
    notOpened_one: 'The file was not opened',
    notOpened_other: '{{count}} files were not opened',
    reason: {
      noWorkflow: 'There is no BioNodulo workflow in it.',
      broken: 'It is damaged: this is not valid JSON.',
      unreadable: 'It could not be read. A folder cannot be opened.',
      tooLarge: 'It is larger than {{limit}} MB.',
      accountChanged: 'The account changed while it was being opened. Drop it again.',
      converted: 'Drop it alone to review it in the Import dialog.',
      other: 'Only workflow files open here.',
      otherLocal: 'Only workflow files open here. Put data files into the workspace folder shown in the Files panel, then choose them with Browse in a node.',
      otherCloud: 'Only workflow files open here. Upload data files in the Files panel.',
    },
    tooMany: 'Drop at most {{limit}} files at a time.',
    oneInSession: 'In a shared session, drop one file at a time.',
  },
});
