// Everything that opens, closes or moves a part of the editor's layout. These
// are the only writers of the layout atoms' open state; commands, the rail,
// the panels and the app's run handlers all come through here.

import { getDefaultStore, useAtomValue } from 'jotai';
import { setModalOpen } from '../modals/modalRegistry';
import { nodeSearchFocusAtom, showCommentsAtom } from '../../state/uiAtoms';
import {
  consoleOpenAtom,
  floatingPanelsAtom,
  focusModeAtom,
  openPanelsAtom,
  panelWidthsAtom,
  railTabAtom,
  rightDockedPanelsAtom,
  runsDrawerOpenAtom,
  type FloatingPosition,
} from '../../state/layoutAtoms';
import { activateConsolePanel, consoleHidesRailPanel, toggledRailPanel } from '../../utils/panelLayout';
import { getPanel, isDialogPanel, type PanelId } from '../panels/panelRegistry';
import { shellLayoutAtom } from './shellLayout';

const store = getDefaultStore();

export const PANEL_MIN_WIDTH = 280;
export const PANEL_MAX_WIDTH = 620;

export function showConsole(): void {
  store.set(consoleOpenAtom, true);
}

export function hideConsole(): void {
  store.set(consoleOpenAtom, false);
}

export function toggleConsole(): void {
  store.set(consoleOpenAtom, open => !open);
}

/** The console's open state and what can be done to it. */
export function useConsole(): { open: boolean; toggle(): void; show(): void; hide(): void } {
  const open = useAtomValue(consoleOpenAtom);
  return { open, toggle: toggleConsole, show: showConsole, hide: hideConsole };
}

function consoleExclusive(): boolean {
  return store.get(shellLayoutAtom).console.exclusive;
}

/** The console is open over the space this panel would take, so the panel is out of sight. */
function hiddenByConsole(id: PanelId): boolean {
  return consoleHidesRailPanel(consoleExclusive(), store.get(consoleOpenAtom), store.get(focusModeAtom),
    Boolean(store.get(floatingPanelsAtom)[id]));
}

/**
 * Shows a panel and lights its rail button. A panel the console would cover
 * closes the console; any panel closes an open dialog panel.
 */
export function openPanel(id: PanelId): void {
  getPanel(id).beforeOpen?.();
  if (hiddenByConsole(id)) hideConsole();
  store.set(openPanelsAtom, open => [...open.filter(other => other !== id && !isDialogPanel(other)), id]);
  store.set(railTabAtom, id);
}

export function closePanel(id: PanelId): void {
  store.set(openPanelsAtom, open => open.filter(other => other !== id));
  if (store.get(railTabAtom) === id) store.set(railTabAtom, null);
}

/** What a rail button does: closes its lit panel, but reveals one the console is hiding instead. */
export function togglePanel(id: PanelId): void {
  if (toggledRailPanel(store.get(railTabAtom), id, hiddenByConsole(id)) === null) closePanel(id);
  else openPanel(id);
}

/** Opens the Nodes panel, or keeps it open, and puts the caret in its search box. */
export function openNodeSearch(): void {
  openPanel('nodes');
  store.set(nodeSearchFocusAtom, request => request + 1);
}

export function setRunsDrawerOpen(open: boolean): void {
  store.set(runsDrawerOpenAtom, open);
}

export function setCommentsOpen(open: boolean): void {
  store.set(showCommentsAtom, open);
}

// The drawers share the console's width. When the console has the canvas to
// itself, asking for a drawer closes the console and shows the drawer instead
// of toggling it.

export function toggleRunsDrawer(): void {
  activateConsolePanel(consoleExclusive(), next => store.set(runsDrawerOpenAtom, next), hideConsole, true);
}

export function toggleComments(): void {
  activateConsolePanel(consoleExclusive(), next => store.set(showCommentsAtom, next), hideConsole, true);
}

export function openAIDrawer(): void {
  activateConsolePanel(consoleExclusive(), next => setModalOpen('ai', next), hideConsole);
}

export function toggleFocusMode(): void {
  store.set(focusModeAtom, on => !on);
}

function clampPanelWidth(width: number): number {
  return Math.max(PANEL_MIN_WIDTH, Math.min(PANEL_MAX_WIDTH, Math.round(width)));
}

export function setPanelWidth(id: PanelId, width: number): void {
  store.set(panelWidthsAtom, widths => ({ ...widths, [id]: clampPanelWidth(width) }));
}

/** Moves a floating panel, kept inside the window; null docks it again. */
export function setFloatingPanel(id: PanelId, position: FloatingPosition | null): void {
  store.set(floatingPanelsAtom, floats => {
    const next = { ...floats };
    if (position) {
      next[id] = {
        x: Math.max(12, Math.min(window.innerWidth - 320, Math.round(position.x))),
        y: Math.max(8, Math.min(window.innerHeight - 180, Math.round(position.y))),
      };
    } else {
      delete next[id];
    }
    return next;
  });
}

/** Floats a docked panel, cascading by its place among the open panels, or docks a floating one. */
export function toggleFloatingPanel(id: PanelId): void {
  if (store.get(floatingPanelsAtom)[id]) {
    setFloatingPanel(id, null);
    return;
  }
  const index = store.get(openPanelsAtom).indexOf(id);
  setFloatingPanel(id, { x: 80 + index * 28, y: 72 + index * 24 });
}

export function setPanelSide(id: PanelId, side: 'left' | 'right'): void {
  store.set(rightDockedPanelsAtom, docked => {
    if (Boolean(docked[id]) === (side === 'right')) return docked;
    const next = { ...docked };
    if (side === 'right') next[id] = true;
    else delete next[id];
    return next;
  });
}

export function togglePanelSide(id: PanelId): void {
  setPanelSide(id, store.get(rightDockedPanelsAtom)[id] ? 'left' : 'right');
}
