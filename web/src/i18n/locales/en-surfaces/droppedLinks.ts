// The droppedLinks strings: what the editor says about links it left out of a
// workflow it just opened. Only code that loads on first use shows them. The
// module that shows them imports this file, so the strings arrive in its chunk,
// before they first render.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  droppedLinks: {
    title_one: '{{count}} link of "{{name}}" was left out',
    title_other: '{{count}} links of "{{name}}" were left out',
    message_one: 'It could not be read, or it leads to a node that is not there. Check the inputs of the nodes before you run.',
    message_other: 'They could not be read, or they lead to nodes that are not there. Check the inputs of the nodes before you run.',
  },
});
