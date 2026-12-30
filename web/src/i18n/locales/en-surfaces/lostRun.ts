// What is said about a stopped cloud run whose answer was lost. The module that
// says it (features/cloudRuns/lostRunNotices) is loaded when that first
// happens, and imports this file, so the strings arrive with it.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  lostRun: {
    // The message card shows three lines of the text: the first message says there what to do.
    mayStartTitle: 'One stopped run of "{{name}}" may still start',
    mayStartMessage: 'If it does, the editor cancels it and tells you. Keep this page open for a few minutes. If you hear nothing, check History in the cloud editor.',
    cancelledTitle: 'A run you stopped turned up and was cancelled',
    cancelledMessage: 'The website\'s answer about one run of "{{name}}" was lost, so Stop could not reach it at first. It is cancelled now.',
  },
});
