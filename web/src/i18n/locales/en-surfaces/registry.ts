// The registry strings that only surfaces loaded on first use show. The
// modules that show them import this file, so the strings arrive in their
// chunk, before they first render. The registry strings of the start-up path
// are in ../en.ts.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  registry: {
    addDefinition: 'Add reference node',
    addFailed: 'Could not add registry node',
    addLinked: 'Add {{name}}',
    adding: 'Adding…',
    back: 'Back to nodes',
    exactLinked: 'Exact linked app nodes (execution depends on your environment):',
    generatedExplanation: 'Every bio.tools record can be added as a reference node. These generated definitions have no execution binding or inferred ports. Exact linked app nodes are shown separately where available.',
    loading: 'Loading registry nodes…',
    loadingMetadata: 'Loading registry metadata…',
    matches: '{{matches}} matches · {{total}} registry records',
    next: 'Next',
    previous: 'Previous',
    search: 'Search bio.tools registry',
    unavailable: 'Registry nodes are unavailable.',
    unspecifiedType: 'Type unspecified',
    updated: 'Snapshot',
  },
});
