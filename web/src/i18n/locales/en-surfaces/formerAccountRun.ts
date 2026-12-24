// The strings of a cloud run that was started just before the account was
// changed. The module that shows them (features/runs/cloudRunTrouble) is loaded
// when that first happens, and imports this file, so the strings arrive with it.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  formerAccountRun: {
    title: 'The run was started in the account used before',
    message: "'{{name}}' runs there and uses that account's credits. Sign in to that account again to follow or stop it.",
    sheetMessage: "The rows up to row {{row}} ({{name}}) run there and use that account's credits. No run was started after it. Sign in to that account again to follow or stop them.",
  },
});
