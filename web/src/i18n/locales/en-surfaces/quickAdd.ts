// The strings only the open Quick Add shows. Its waiting search box and the
// messages of the canvas are start-up strings (../en.ts).
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  quickAdd: {
    resultsAria: 'Nodes',
    recent: 'Recent',
    favourites: 'Favourites',
    fits: 'Nodes that fit',
    accepts: 'accepts {{type}}',
    produces: 'produces {{type}}',
    removeFilter: 'Remove filter: {{filter}}',
    noMatches: 'No nodes match "{{query}}"',
    typeToSearch: 'Type to search for a node.',
    hint: 'Enter to add · Esc to close',
  },
});
