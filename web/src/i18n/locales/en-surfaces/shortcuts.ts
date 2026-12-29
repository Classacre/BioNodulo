// The shortcuts strings. Only surfaces that load on first use show them. The
// modules that show them import this file, so the strings arrive in their
// chunk, before they first render.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  shortcuts: {
    title: 'Keyboard shortcuts',
    searchLabel: 'Search keyboard shortcuts',
    searchPlaceholder: 'Search shortcuts...',
    reset: 'Reset',
    resetAll: 'Reset all',
    recording: 'Press keys...',
    conflict: 'Conflict',
    conflictSummary_one: '{{count}} shortcut conflict detected',
    conflictSummary_other: '{{count}} shortcut conflicts detected',
    empty: 'No shortcuts found',
    unassigned: 'No shortcut assigned',
    gesturesTitle: 'Mouse and touchpad',
    scopes: {
      global: 'Global',
      canvas: 'Canvas only',
      modal: 'Modal only',
    },
  },
});
