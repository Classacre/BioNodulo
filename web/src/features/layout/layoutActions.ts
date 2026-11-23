// Everything that opens, closes or moves a part of the editor's layout. These
// are the only writers of the layout atoms' open state; commands, the rail,
// the panels and the app's run handlers all come through here.

import { getDefaultStore, useAtomValue } from 'jotai';
import { nodeSearchFocusAtom } from '../../state/uiAtoms';
import {
  consoleOpenAtom,
  floatingPanelsAtom,
  focusModeAtom,
  lastDockSideAtom,
  openPanelsAtom,
  panelWidthsAtom,
  rightDockedPanelsAtom,
  type FloatingPosition,
} from '../../state/layoutAtoms';
import { getPanel, isDialogPanel, type PanelId } from '../panels/panelRegistry';
import {
  PANEL_MAX_WIDTH,
  PANEL_MIN_WIDTH,
  assistantKeptAtom,
  rightDockAtom,
  type DockSideName,
  type RightDock,
} from './dockLayout';
import { shellLayoutAtom } from './shellLayout';

const store = getDefaultStore();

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

/** The side a panel docks on; null for one that floats or shows itself as a dialog. */
function dockSideOf(id: PanelId): DockSideName | null {
  if (isDialogPanel(id) || store.get(floatingPanelsAtom)[id]) return null;
  return store.get(rightDockedPanelsAtom)[id] ? 'right' : 'left';
}

/**
 * The right side is about to show something other than the assistant: an
 * assistant shown there is kept, hidden, instead of closing with its reply
 * and its unsent message.
 */
function keepAssistantOutOfSight(): void {
  if (store.get(rightDockAtom) === 'ai') store.set(assistantKeptAtom, true);
}

/**
 * Gives a docked panel its side to itself: another panel docked there closes,
 * and on the right so does whatever the right side held (an assistant is kept
 * out of sight).
 */
function claimSide(id: PanelId): void {
  const side = dockSideOf(id);
  if (!side) return;
  store.set(openPanelsAtom, open => {
    const kept = open.filter(other => other === id || dockSideOf(other) !== side);
    return kept.length === open.length ? open : kept;
  });
  if (side === 'right') {
    keepAssistantOutOfSight();
    store.set(rightDockAtom, null);
  }
  store.set(lastDockSideAtom, side);
}

/** Open, but out of sight because the two sides do not fit beside each other. */
function panelCollapsed(id: PanelId): boolean {
  return store.get(shellLayoutAtom).panels.some(panel => panel.id === id && panel.collapsed);
}

/**
 * Shows a panel; its rail button is lit while it is open. A docked panel
 * takes its side from what was there; any panel closes an open dialog panel.
 */
export function openPanel(id: PanelId): void {
  getPanel(id).beforeOpen?.();
  store.set(openPanelsAtom, open => [...open.filter(other => other !== id && !isDialogPanel(other)), id]);
  claimSide(id);
}

export function closePanel(id: PanelId): void {
  store.set(openPanelsAtom, open => open.filter(other => other !== id));
}

/** What a rail button does: closes its panel, but brings back one that is out of sight instead. */
export function togglePanel(id: PanelId): void {
  if (store.get(openPanelsAtom).includes(id) && !panelCollapsed(id)) closePanel(id);
  else openPanel(id);
}

/** Opens the Nodes panel, or keeps it open, and puts the caret in its search box. */
export function openNodeSearch(): void {
  openPanel('nodes');
  store.set(nodeSearchFocusAtom, request => request + 1);
}

/**
 * Puts the Runs panel, the AI assistant, the comments or the inspector on the
 * right side, in place of what was there: one of them at a time, and not
 * beside a rail panel docked on the right. An assistant that was shown there
 * is kept out of sight, and showing it brings back the one that was kept.
 */
export function openRightDock(dock: RightDock): void {
  store.set(openPanelsAtom, open => {
    const kept = open.filter(id => dockSideOf(id) !== 'right');
    return kept.length === open.length ? open : kept;
  });
  if (dock === 'ai') store.set(assistantKeptAtom, false);
  else keepAssistantOutOfSight();
  store.set(rightDockAtom, dock);
  store.set(lastDockSideAtom, 'right');
}

/** Closes it; closing the assistant on purpose also ends one that was kept out of sight. */
export function closeRightDock(dock: RightDock): void {
  if (dock === 'ai') store.set(assistantKeptAtom, false);
  if (store.get(rightDockAtom) === dock) store.set(rightDockAtom, null);
}

/** What its button does: closes it, but brings it back when it is out of sight for want of room. */
export function toggleRightDock(dock: RightDock): void {
  const shown = store.get(shellLayoutAtom).rightDock;
  if (shown?.id === dock && !shown.collapsed) closeRightDock(dock);
  else openRightDock(dock);
}

export function setRunsDrawerOpen(open: boolean): void {
  if (open) openRightDock('runs');
  else closeRightDock('runs');
}

export function toggleRunsDrawer(): void {
  toggleRightDock('runs');
}

export function setCommentsOpen(open: boolean): void {
  if (open) openRightDock('comments');
  else closeRightDock('comments');
}

export function toggleComments(): void {
  toggleRightDock('comments');
}

export function toggleAIDrawer(): void {
  toggleRightDock('ai');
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
  if (!position && store.get(openPanelsAtom).includes(id)) claimSide(id);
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
  if (store.get(openPanelsAtom).includes(id)) claimSide(id);
}

export function togglePanelSide(id: PanelId): void {
  setPanelSide(id, store.get(rightDockedPanelsAtom)[id] ? 'left' : 'right');
}
