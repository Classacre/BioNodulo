// The openWorkflow strings. Only surfaces that load on first use show them. The
// modules that show them import this file, so the strings arrive in their
// chunk, before they first render.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  openWorkflow: {
    empty: 'No saved workflows yet. Create your first one.',
    loadFailed: 'Could not load your saved workflows. Check your connection and try again.',
    new: 'New workflow',
    title: 'Open workflow',
  },
});
