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
  INSPECTOR_MAX_WIDTH,
  INSPECTOR_MIN_WIDTH,
  PANEL_MAX_WIDTH,
  PANEL_MIN_WIDTH,
  assistantKeptAtom,
  inspectorWidthAtom,
  rightDockAtom,
  type DockSideName,
  type RightDock,
} from './dockLayout';
import { panelWaiting, shellLayoutAtom } from './shellLayout';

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
  return panelWaiting(store.get(shellLayoutAtom), id);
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

// Where the focus was when each right-side occupant was last opened: a button
// in the top bar, a menu item, a field on the canvas. The page body is no
// place to come back to, and neither is the right side being replaced.
const rightDockOpeners = new Map<RightDock, HTMLElement>();

function rememberRightDockOpener(dock: RightDock): void {
  const focused = document.activeElement;
  if (!(focused instanceof HTMLElement) || focused === document.body || focused.closest('.right-dock, .right-dock-kept')) {
    rightDockOpeners.delete(dock);
  } else {
    rightDockOpeners.set(dock, focused);
  }
}

/**
 * The element a right-side occupant was opened from, while it can take the
 * focus back: still on the page and not inside something out of sight.
 */
export function rightDockOpener(dock: RightDock): HTMLElement | null {
  const element = rightDockOpeners.get(dock);
  return element?.isConnected && !element.closest('[inert]') ? element : null;
}

/**
 * Puts the Runs panel, the AI assistant, the comments or the inspector on the
 * right side, in place of what was there: one of them at a time, and not
 * beside a rail panel docked on the right. An assistant that was shown there
 * is kept out of sight, and showing it brings back the one that was kept.
 */
export function openRightDock(dock: RightDock): void {
  rememberRightDockOpener(dock);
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

export function toggleComments(): void {
  toggleRightDock('comments');
}

export function toggleAIDrawer(): void {
  toggleRightDock('ai');
}

export function toggleFocusMode(): void {
  store.set(focusModeAtom, on => !on);
}

/**
 * Sets the width a panel asks for, within the panel limits. A panel on
 * screen is not made wider than the layout can show it (the canvas keeps its
 * minimum beside it): resizing stops there, and what is stored is what shows.
 */
export function setPanelWidth(id: PanelId, width: number): void {
  const shown = store.get(shellLayoutAtom).panels.find(panel => panel.id === id && !panel.collapsed);
  const max = Math.max(PANEL_MIN_WIDTH, Math.min(PANEL_MAX_WIDTH, shown?.max ?? PANEL_MAX_WIDTH));
  store.set(panelWidthsAtom, widths => ({ ...widths, [id]: Math.max(PANEL_MIN_WIDTH, Math.min(max, Math.round(width))) }));
}

/**
 * Sets the width the inspector asks for, within its limits, and no wider
 * than the layout can show it beside the canvas's minimum.
 */
export function setInspectorWidth(width: number): void {
  const shown = store.get(shellLayoutAtom).inspector;
  const max = Math.max(INSPECTOR_MIN_WIDTH, Math.min(INSPECTOR_MAX_WIDTH, shown?.max ?? INSPECTOR_MAX_WIDTH));
  store.set(inspectorWidthAtom, Math.max(INSPECTOR_MIN_WIDTH, Math.min(max, Math.round(width))));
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
