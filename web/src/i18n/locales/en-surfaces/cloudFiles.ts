// The strings of a cloud run refused for files the cloud does not have. The
// module that shows them (features/runs/cloudFileRefusal) is loaded when that
// first happens, and imports this file, so the strings arrive with it.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  cloudFiles: {
    title: 'The cloud does not have these files',
    place: "'{{file}}' in {{step}}, field {{input}}",
    hosted: 'Nothing was started or charged. {{files}}. Upload the file in Files and choose it in the step, give a web address in an input step, or clear the field if the step does not need it.',
    desktop: 'Nothing was started or charged. {{files}}. Check that the file is still there, give a web address in an input step, or press Run to run on this computer.',
    inText: 'A file named inside a longer text cannot be sent to the cloud. {{files}}. Run this workflow on your own computer.',
  },
});
