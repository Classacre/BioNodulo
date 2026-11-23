// Where everything around the canvas goes, derived from the layout atoms: what
// each side of the canvas holds and how wide it is, whether the docks take a
// column or lie over the canvas, and what they cover of it. The shell renders
// from it and the layout actions decide from it, so both always agree.

import { atom } from 'jotai';
import {
  aiDrawerWidthAtom,
  consoleOpenAtom,
  editorBoundsAtom,
  floatingPanelsAtom,
  focusModeAtom,
  lastDockSideAtom,
  openPanelsAtom,
  panelWidthsAtom,
  rightDockedPanelsAtom,
  type EditorBounds,
} from '../../state/layoutAtoms';
import { isDialogPanel, type PanelId } from '../panels/panelRegistry';
import {
  COMMENTS_DOCK_WIDTH,
  RUNS_DOCK_WIDTH,
  assistantKeptAtom,
  assistantReplyAtom,
  dockLayout,
  rightDockAtom,
  type DockRequest,
  type DockSide,
  type RightDock,
} from './dockLayout';

/** A docked panel's width when the user has not set one. */
export const DEFAULT_PANEL_WIDTH = 340;
/** The rail's column. */
export const RAIL_WIDTH = 64;

export interface PanelPlacement {
  id: PanelId;
  placement: 'left' | 'right' | 'float';
  width: number;
  /** Mounted but out of sight: the side has no room, or a newer panel holds it. */
  collapsed: boolean;
}

export interface ShellLayout {
  bounds: EditorBounds;
  /** 'docked': the docks are columns beside the canvas. 'overlay': they lie over it. */
  mode: 'docked' | 'overlay';
  /** Every open panel that is not a dialog, in the order they were opened. */
  panels: PanelPlacement[];
  /** What the right side holds besides a rail panel, and whether there is room to show it. */
  rightDock: { id: RightDock; collapsed: boolean } | null;
  /** The assistant is open but something else has the right side: mounted, hidden, taking no column. */
  assistantKept: boolean;
  /** Open panels that show themselves as a dialog. */
  dialogs: PanelId[];
  /** What the docks cover of the canvas on each side; 0 where a dock has its own column. */
  insets: { left: number; right: number };
  consoleOpen: boolean;
}

function rightDockRequest(dock: RightDock | null, aiWidth: number): DockRequest | null {
  if (dock === 'runs') return { width: RUNS_DOCK_WIDTH, resizable: false };
  if (dock === 'comments') return { width: COMMENTS_DOCK_WIDTH, resizable: false };
  // The assistant has a width once its drawer is on screen; popped out to a window it takes none.
  if (dock === 'ai' && aiWidth > 0) return { width: aiWidth, resizable: false };
  return null;
}

export const shellLayoutAtom = atom<ShellLayout>(get => {
  const bounds = get(editorBoundsAtom);
  const open = get(openPanelsAtom);
  const floats = get(floatingPanelsAtom);
  const widths = get(panelWidthsAtom);
  const rightDocked = get(rightDockedPanelsAtom);
  const rightDock = get(rightDockAtom);

  const framed = open.filter(id => !isDialogPanel(id));
  const docked = framed.filter(id => !floats[id]);
  const width = (id: PanelId) => widths[id] ?? DEFAULT_PANEL_WIDTH;
  // The layout actions keep one docked panel per side; were there more, the newest shows.
  const newest = (ids: PanelId[]): PanelId | undefined => ids[ids.length - 1];
  const leftPanel = newest(docked.filter(id => !rightDocked[id]));
  const rightPanel = newest(docked.filter(id => rightDocked[id]));
  const panelRequest = (id: PanelId | undefined): DockRequest | null => (id ? { width: width(id), resizable: true } : null);

  const docks = dockLayout({
    windowWidth: bounds.windowWidth,
    mainWidth: Math.max(0, bounds.windowWidth - RAIL_WIDTH),
    left: panelRequest(leftPanel),
    right: panelRequest(rightPanel) ?? rightDockRequest(rightDock, get(aiDrawerWidthAtom)),
    lastOpened: get(lastDockSideAtom),
  });

  const placed = (id: PanelId): PanelPlacement => {
    if (floats[id]) return { id, placement: 'float', width: Math.min(width(id), bounds.width), collapsed: false };
    const placement = rightDocked[id] ? 'right' : 'left';
    const side: DockSide | null = id === (placement === 'left' ? leftPanel : rightPanel) ? docks[placement] : null;
    return { id, placement, width: side?.width ?? width(id), collapsed: side?.collapsed ?? true };
  };
  const shown = (side: DockSide | null) => (side && !side.collapsed ? side.width : 0);
  const covers = docks.mode === 'overlay' && !get(focusModeAtom);

  return {
    bounds,
    mode: docks.mode,
    panels: framed.map(placed),
    rightDock: rightDock && { id: rightDock, collapsed: rightPanel ? true : docks.right?.collapsed ?? false },
    assistantKept: rightDock !== 'ai' && get(assistantKeptAtom),
    dialogs: open.filter(isDialogPanel),
    insets: { left: covers ? shown(docks.left) : 0, right: covers ? shown(docks.right) : 0 },
    consoleOpen: get(consoleOpenAtom),
  };
});

/**
 * What the AI button says about an assistant that is open but out of sight
 * (kept behind another occupant, or no room for it): a reply on its way, or
 * one that arrived while it was hidden. Nothing while the assistant is shown.
 */
export const assistantMarkAtom = atom<'replying' | 'replied' | null>(get => {
  const { rightDock, assistantKept } = get(shellLayoutAtom);
  const hidden = assistantKept || (rightDock?.id === 'ai' && rightDock.collapsed);
  if (!hidden) return null;
  const reply = get(assistantReplyAtom);
  if (reply.running) return 'replying';
  return reply.unseen ? 'replied' : null;
});
