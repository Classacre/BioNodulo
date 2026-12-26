// The olderInputs strings: what the editor says about a workflow that gave one
// setting two values, one of them in a field its step no longer has. Only code
// that loads on first use shows them. The module that shows them imports this
// file, so the strings arrive in its chunk, before they first render.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  olderInputs: {
    title_one: '{{count}} setting of "{{name}}" had two values',
    title_other: '{{count}} settings of "{{name}}" had two values',
    message_one: 'It was saved with a second field, which the step no longer has. The step now shows the value that counts. Check: {{settings}}.',
    message_other: 'They were saved with second fields, which the steps no longer have. Each step now shows the value that counts. Check: {{settings}}.',
    setting: '{{step}}, {{input}}: {{value}} (not {{other}})',
    link: 'what its link brings',
  },
});
