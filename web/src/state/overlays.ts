import { hasOpenModalLayer } from './dialogStack';

// Modal, dropdown and popover surfaces mark themselves with one of these, so
// key bindings can stay quiet while the user is interacting with one.
const OVERLAY_SELECTORS = ['.modal-overlay', '.bn-ui-overlay', '[data-overlay="true"]'].join(',');

/**
 * Whether an overlay is mounted right now: a modal that traps focus, or a
 * surface marked as one. Asked on a key press, which is rare next to DOM
 * mutations, so the document is queried then instead of being watched.
 */
export function hasOpenOverlay(): boolean {
  if (hasOpenModalLayer()) return true;
  return typeof document !== 'undefined' && document.querySelector(OVERLAY_SELECTORS) !== null;
}
