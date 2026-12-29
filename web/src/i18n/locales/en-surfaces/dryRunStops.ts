// The strings of a dry run that names the steps the run would stop at. The
// module that shows them (features/runs/dryRunStops) is loaded when a dry run
// first finds one, and imports this file, so the strings arrive with it.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  dryRunStops: {
    // The names stand before the reason: the first look of the message shows three lines.
    message_one: 'The run stops at this step if it starts a tool: {{names}}. The tools of this workflow are not installed and Environment isolation is set to Always.',
    message_other: 'The run stops at these {{count}} steps if they start a tool: {{names}}. The tools of this workflow are not installed and Environment isolation is set to Always.',
  },
});
