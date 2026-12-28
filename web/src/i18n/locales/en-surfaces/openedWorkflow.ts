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
    passwordsTitle_one: 'One password or key has to be entered again',
    passwordsTitle_other: '{{count}} passwords and keys have to be entered again',
    passwordsMessage: 'They were left out when the workflow was exported or shared: {{places}}. It runs once they are filled in.',
    andMore: '{{places}} and {{count}} more',
    besideTitle: 'Opened in a tab of its own',
    besideMessage: 'You can view "{{workflow}}" but not change it, so this opened beside it. The shared workflow is as it was.',
  },
});
