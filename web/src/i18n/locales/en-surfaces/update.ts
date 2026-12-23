// The update strings. Only the desktop app's update offer, loaded on first
// use, shows them; it imports this file, so the strings arrive in its chunk.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  update: {
    availableTitle: 'BioNodulo {{version}} is available',
    availableMessage: 'Installing restarts the app, so finish or stop any running workflow first.',
    installNow: 'Install and restart',
    downloadingTitle: 'Downloading BioNodulo {{version}}…',
    failedTitle: 'Update failed',
  },
});
