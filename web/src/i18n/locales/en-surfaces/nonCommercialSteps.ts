// The words of the one refusal a license can make: a step whose program may be
// used for research that is not paid for cannot run in BioNodulo's cloud. The
// module that says them (features/runs/cloudRunTrouble) is loaded when a cloud
// run is first refused for it, and imports this file, so the strings arrive
// with it.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  nonCommercialSteps: {
    title: 'This workflow cannot run in the cloud',
    // The reason is the end of a sentence, so it reads as one line.
    message_one: '{{names}} uses a program that {{reason}}. Run the workflow on this computer instead, where that license is yours.',
    message_other: 'These {{count}} steps use a program that {{reason}}: {{names}}. Run the workflow on this computer instead, where that license is yours.',
  },
});
