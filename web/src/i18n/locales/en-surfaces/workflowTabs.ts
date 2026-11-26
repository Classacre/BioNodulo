// The workflowTabs strings that only surfaces loaded on first use show. The
// modules that show them import this file, so the strings arrive in their
// chunk, before they first render. The workflowTabs strings of the start-up path
// are in ../en.ts.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  workflowTabs: {
    closedMany_one: 'Closed {{count}} tab',
    closedMany_other: 'Closed {{count}} tabs',
    close: {
      titleOne: 'Close “{{name}}”?',
      titleMany_one: 'Close {{count}} workflow?',
      titleMany_other: 'Close {{count}} workflows?',
      localErrorOne: 'This workflow could not be saved on this computer.',
      localErrorMany: 'These workflows could not be saved on this computer: {{names}}.',
      cloudErrorOne: 'Its changes could not be saved to the cloud.',
      conflictOne: 'Someone else saved a newer version, so its changes are not saved. Save keeps them as a copy.',
      goneOne: 'Someone deleted it from the cloud, so its changes are not saved. Save keeps them as a new workflow.',
      cloudMany: 'Their changes are not saved to the cloud: {{names}}.',
      signedOutOne: 'It is kept only in this browser until you sign in. Closing it discards it.',
      signedOutMany: 'They are kept only in this browser until you sign in: {{names}}. Closing them discards them.',
      saveCopy: 'Save a copy',
      closeAnyway: 'Close anyway',
      discard: 'Discard',
    },
  },
});
