// The strings for a bionodulo://open link that cannot be followed. Only the
// desktop app's session, loaded on first use, shows them; it imports this
// file, so the strings arrive in its chunk.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  deepLink: {
    invalidTitle: 'Invalid collaboration link',
    invalidMessage: 'The link has no valid address for the computer that hosts the room. Ask the person who shared it for a new link.',
  },
});
