// The outputDiff strings that only surfaces loaded on first use show. The
// modules that show them import this file, so the strings arrive in their
// chunk, before they first render. The outputDiff strings of the start-up path
// are in ../en.ts.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  outputDiff: {
    title: 'Compare runs',
    runA: 'Run A',
    runB: 'Run B',
    loadingSuffix: ' (loading...)',
    noRunSelected: 'No run selected',
    summaryCounts: '{{nodes}} - {{artifacts}}',
    nodeCount_one: '{{count}} node',
    nodeCount_other: '{{count}} nodes',
    artifactCount_one: '{{count}} artifact',
    artifactCount_other: '{{count}} artifacts',
    startedAt: '- started {{time}}',
    perNodeStatus: 'Per-node status ({{count}})',
    artifacts: 'Artifacts ({{count}})',
    noNodes: 'No nodes in either run.',
    noArtifacts: 'Neither run produced artifacts yet.',
    picker: {
      emptyOption: '- pick a run -',
      optionLabel: '{{name}} - {{status}} - {{runId}}',
    },
    errors: {
      title: 'Errors',
      messageLabel: 'message',
      leftRun: 'Left run: {{message}}',
      rightRun: 'Right run: {{message}}',
      leftRunLoad: 'Could not load the left run',
      rightRunLoad: 'Could not load the right run',
    },
  },
});
