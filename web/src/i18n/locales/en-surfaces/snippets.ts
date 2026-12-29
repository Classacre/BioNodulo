// The snippets strings that only surfaces loaded on first use show. The
// modules that show them import this file, so the strings arrive in their
// chunk, before they first render. The snippets strings of the start-up path
// are in ../en.ts.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  snippets: {
    selectAtLeastOne: 'Select at least one node to save as a snippet',
    singleDefaultName: '{{name}} snippet',
    multiDefaultName_one: '{{count}}-node snippet',
    multiDefaultName_other: '{{count}}-node snippet',
    savePromptMessage: 'The selected nodes and the edges between them will be saved locally for reuse.',
    savePromptInputLabel: 'Snippet name',
    savedTitle: 'Snippet saved',
    savedMessage_one: '{{count}} node',
    savedMessage_other: '{{count}} nodes',
  },
});
