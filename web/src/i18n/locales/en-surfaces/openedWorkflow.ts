// The openedWorkflow strings: what the editor says about a workflow it just
// opened. Only code that loads on first use shows them. The module that shows
// them imports this file, so the strings arrive in its chunk, before they
// first render.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  openedWorkflow: {
    placedTitle_one: '{{count}} node had no position in the file',
    placedTitle_other: '{{count}} nodes had no position in the file',
    placedMessage: 'Each was given a place, inside subgraphs too. "Arrange nodes" lays out the level on screen.',
    besideTitle: 'Opened in a tab of its own',
    besideMessage: 'You can view "{{workflow}}" but not change it, so this opened beside it. The shared workflow is as it was.',
  },
});
