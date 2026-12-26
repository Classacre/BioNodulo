// The olderInputs strings: what the editor says about a workflow that gave one
// setting two values, one of them in a field its step no longer has. Only code
// that loads on first use shows them. The module that shows them imports this
// file, so the strings arrive in its chunk, before they first render.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  olderInputs: {
    title_one: '{{count}} setting of "{{name}}" had two values',
    title_other: '{{count}} settings of "{{name}}" had two values',
    message_one: '{{settings}}. The second field is gone: change the value on the step if you meant the other one.',
    message_other: '{{settings}}. The second fields are gone: change a value on its step if you meant the other one.',
    setting: '{{step}}, {{input}}: {{value}} counts, not {{other}}',
    link: 'what its link brings',
  },
});
