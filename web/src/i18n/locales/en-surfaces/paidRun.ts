// The question before a paid run inside a chat (mcp/paidRunQuestion.ts).
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  paidRun: {
    confirm: 'Confirm paid run',
    larger: 'You asked for {{need}}: the next machine is {{machine}}, and the run is charged for that one.',
    machine: 'Run the saved workflow {{workflow}} on {{machine}} for team {{team}}?',
    rate: 'The rate is {{credits}} BioNodulo credits per hour; {{remaining}} credits remain. The final charge depends on duration. This authorizes one run attempt.',
    title: 'Review paid cloud run',
    withGpus: '{{machine}} with {{gpus}} A10 GPU(s)',
  },
});
