import { atom } from 'jotai';

// UI selection state. The shell's layout (rail, console, drawers, focus mode)
// lives in state/layoutAtoms.
export const selectedNodeIdAtom = atom<string | null>(null);
// Bumped by everything that opens the node search (rail, Ctrl+2, Ctrl+F, the
// canvas "Add node" item) so the Nodes panel focuses its search box even when
// it is already open.
export const nodeSearchFocusAtom = atom(0);
