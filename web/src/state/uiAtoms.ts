import { atom } from 'jotai';
import { atomWithStorage } from 'jotai/utils';

// Collab overlay flags. Every other modal opens through the modal registry
// (features/modals/modalRegistry).
export const showInviteDialogAtom = atom(false);
export const showShareDialogAtom = atom(false);
export const showCommentsAtom = atom(false);
export const showVersionsAtom = atom(false);
export const showAuditAtom = atom(false);

// UI selection / shell state
export const selectedNodeIdAtom = atom<string | null>(null);
export const consoleVisibleAtom = atom(false);
// Bumped by everything that opens the node search (rail, Ctrl+2, Ctrl+F, the
// canvas "Add node" item) so the Nodes panel focuses its search box even when
// it is already open.
export const nodeSearchFocusAtom = atom(0);

const FOCUS_MODE_KEY = 'bionodulo.focus_mode';
const LEGACY_FOCUS_MODE_KEY = 'bionodulo.focusMode';

/** Builds before 2026-05-29 stored focus mode as "1"/"0" under
 * bionodulo.focusMode. Copy that preference to the current key once (unless
 * the current key already holds one), then drop the legacy key. */
export function migrateLegacyFocusMode(): void {
  try {
    const legacy = localStorage.getItem(LEGACY_FOCUS_MODE_KEY);
    if (legacy === null) return;
    if (localStorage.getItem(FOCUS_MODE_KEY) === null) {
      localStorage.setItem(FOCUS_MODE_KEY, JSON.stringify(legacy === '1' || legacy === 'true'));
    }
    localStorage.removeItem(LEGACY_FOCUS_MODE_KEY);
  } catch {
    /* storage unavailable: focus mode simply starts off */
  }
}

migrateLegacyFocusMode();

export const focusModeAtom = atomWithStorage<boolean>(FOCUS_MODE_KEY, false);
