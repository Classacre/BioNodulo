// The strings of a cloud run refused for files the cloud does not have, and of
// a run on this computer refused for files only the cloud has. The module that
// shows them (features/runs/cloudFileRefusal) is loaded when that first
// happens, and imports this file, so the strings arrive with it.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  cloudFiles: {
    title: 'The cloud does not have these files',
    place: "'{{file}}' in {{step}}, field {{input}}",
    nothingStarted: 'Nothing was started or charged.',
    hosted: '{{files}}. Upload the file in Files and choose it in the step, give a web address in an input step, or clear the field if the step does not need it.',
    desktop: '{{files}}. Check that the file is still there, give a web address in an input step, or press Run to run on this computer.',
    inText: 'A file named inside a longer text cannot be sent to the cloud. {{files}}. If the step can take the file alone, put nothing else in the field; otherwise run this workflow on your own computer.',
    onlyInCloudTitle: 'This run needs a file that is in the cloud',
    onlyInCloud: '{{files}}. Save it to this computer first (Files, Cloud, right-click, Download) and choose the saved file in the step, or press Run on cloud.',
  },
});
