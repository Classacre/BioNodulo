// The question before Retry repeats a run whose workflow is not the open one
// as it is now. features/runs/retryQuestion.ts imports this file, so the
// strings arrive with the first press of Retry.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  retryQuestion: {
    changedTitle: 'The workflow has changed since this run',
    changedMessage: 'Retry repeats the run of {{time}} with the settings it had then, not with your changes.',
    changed: 'Changed since:',
    more_one: 'and {{count}} more',
    more_other: 'and {{count}} more',
    otherTitle: 'Repeat a run of another workflow?',
    otherMessage: 'This run is of "{{name}}", with the settings it had at {{time}}. The workflow that is open now, "{{open}}", is another one and does not run.',
    repeat: 'Repeat the old run',
    now: 'Run it as it is now',
  },
});
