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
import { AI_DRAWER_MIN_WIDTH } from '../../utils/aiAssistant';
import { isDialogPanel, type PanelId } from '../panels/panelRegistry';
import {
  COMMENTS_DOCK_WIDTH,
  INSPECTOR_MAX_WIDTH,
  INSPECTOR_MIN_WIDTH,
  PANEL_MAX_WIDTH,
  PANEL_MIN_WIDTH,
  RUNS_DOCK_WIDTH,
  assistantKeptAtom,
  assistantReplyAtom,
  dockLayout,
  inspectorWidthAtom,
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
  /** The widest it can be made now (beside the canvas's minimum, or inside the window when it floats): where resizing it stops. */
  max: number;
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
  /**
   * The inspector's width while it holds the right side, and the widest it can
   * be made beside the left side and the canvas's minimum: where resizing it stops.
   */
  inspector: { width: number; max: number } | null;
  /** A left panel is on screen and the inspector, opened now, would put it out of sight for want of room. */
  inspectorHidesLeft: boolean;
  /** The assistant is open but something else has the right side: mounted, hidden, taking no column. */
  assistantKept: boolean;
  /** The widest the assistant's drawer may be on the right side: what the left side leaves beside the canvas's minimum. */
  assistantMaxWidth: number;
  /** Open panels that show themselves as a dialog. */
  dialogs: PanelId[];
  /** What the docks cover of the canvas on each side; 0 where a dock has its own column. */
  insets: { left: number; right: number };
  consoleOpen: boolean;
}

const fixedWidth = (width: number): DockRequest => ({ width, min: width, max: width });

/**
 * The assistant asks for the width its drawer has on screen. The layout may
 * make it narrower, down to its least width; the drawer keeps itself within
 * assistantMaxWidth, which does not depend on its own width.
 */
function assistantRequest(width: number): DockRequest {
  return { width: Math.max(width, AI_DRAWER_MIN_WIDTH), min: AI_DRAWER_MIN_WIDTH, max: Number.POSITIVE_INFINITY };
}

const inspectorRequest = (width: number): DockRequest => ({ width, min: INSPECTOR_MIN_WIDTH, max: INSPECTOR_MAX_WIDTH });

function rightDockRequest(dock: RightDock | null, aiWidth: number, inspectorWidth: number): DockRequest | null {
  if (dock === 'runs') return fixedWidth(RUNS_DOCK_WIDTH);
  if (dock === 'comments') return fixedWidth(COMMENTS_DOCK_WIDTH);
  if (dock === 'inspector') return inspectorRequest(inspectorWidth);
  // The assistant has a width once its drawer is on screen; popped out to a window it takes none.
  if (dock === 'ai' && aiWidth > 0) return assistantRequest(aiWidth);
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
  const panelRequest = (id: PanelId | undefined): DockRequest | null =>
    (id ? { width: width(id), min: PANEL_MIN_WIDTH, max: PANEL_MAX_WIDTH } : null);

  const aiWidth = get(aiDrawerWidthAtom);
  const inspectorWidth = get(inspectorWidthAtom);
  const layoutWith = (right: DockRequest | null, lastOpened = get(lastDockSideAtom)) => dockLayout({
    windowWidth: bounds.windowWidth,
    mainWidth: Math.max(0, bounds.windowWidth - RAIL_WIDTH),
    left: panelRequest(leftPanel),
    right,
    lastOpened,
  });
  const docks = layoutWith(panelRequest(rightPanel) ?? rightDockRequest(rightDock, aiWidth, inspectorWidth));
  // Also before its drawer is measured (it is loading, or back from its own
  // window), so it never shows wider than the layout can hold for a moment.
  const assistantMaxWidth = layoutWith(assistantRequest(aiWidth)).right?.max ?? 0;

  const placed = (id: PanelId): PanelPlacement => {
    if (floats[id]) {
      return { id, placement: 'float', width: Math.min(width(id), bounds.width), max: Math.min(PANEL_MAX_WIDTH, bounds.width), collapsed: false };
    }
    const placement = rightDocked[id] ? 'right' : 'left';
    const side: DockSide | null = id === (placement === 'left' ? leftPanel : rightPanel) ? docks[placement] : null;
    return { id, placement, width: side?.width ?? width(id), max: side?.max ?? width(id), collapsed: side?.collapsed ?? true };
  };
  const shown = (side: DockSide | null) => (side && !side.collapsed ? side.width : 0);
  // Opened now, the inspector would be the side opened last.
  const inspectorHidesLeft = Boolean(docks.left && !docks.left.collapsed
    && layoutWith(inspectorRequest(inspectorWidth), 'right').left?.collapsed);
  const covers = docks.mode === 'overlay' && !get(focusModeAtom);

  return {
    bounds,
    mode: docks.mode,
    panels: framed.map(placed),
    rightDock: rightDock && { id: rightDock, collapsed: rightPanel ? true : docks.right?.collapsed ?? false },
    inspector: rightDock === 'inspector' && !rightPanel && docks.right
      ? { width: docks.right.width, max: docks.right.max }
      : null,
    inspectorHidesLeft,
    assistantKept: rightDock !== 'ai' && get(assistantKeptAtom),
    assistantMaxWidth,
    dialogs: open.filter(isDialogPanel),
    insets: { left: covers ? shown(docks.left) : 0, right: covers ? shown(docks.right) : 0 },
    consoleOpen: get(consoleOpenAtom),
  };
});

/** A rail panel that is open but not shown: its side has no room, or a newer panel holds it. */
export function panelWaiting(layout: ShellLayout, id: PanelId): boolean {
  return layout.panels.some(panel => panel.id === id && panel.collapsed);
}

/** The right-side occupant (Runs, the assistant) is open but not shown for want of room. */
export function rightDockWaiting(layout: ShellLayout, dock: RightDock): boolean {
  return layout.rightDock?.id === dock && layout.rightDock.collapsed;
}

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
