// The question before Retry repeats a run whose workflow is not the open one
// as it is now. features/runs/retryQuestion.ts imports this file, so the
// strings arrive with the first press of Retry.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  retryQuestion: {
    differsTitle: 'The open workflow is not what this run ran',
    differsMessage: 'Retry repeats "{{run}}" with the settings it had.',
    different: 'Different in the open workflow:',
    selection: 'This was a run of selected steps. Either way only those steps run again, with the steps they need.',
    selectionGone: 'This was a run of selected steps, and none of them is in the open workflow.',
    whole: 'Running it as it is now runs the whole workflow.',
    more_one: 'and {{count}} more',
    more_other: 'and {{count}} more',
    otherTitle: 'Repeat a run of another workflow?',
    otherMessage: 'This run is of "{{name}}", with the settings it had at {{time}}. The workflow that is open now, "{{open}}", is another one and does not run.',
    repeat: 'Repeat the old run',
    now: 'Run it as it is now',
  },
});
