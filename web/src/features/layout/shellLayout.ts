// Where everything around the canvas goes, derived from the layout atoms: the
// drawers' reserved width, the docked panels that fit, the insets the canvas
// controls keep clear of, and whether the console has the canvas to itself.
// The shell renders from it and the layout actions decide from it, so both
// always agree.

import { atom } from 'jotai';
import { showCommentsAtom } from '../../state/uiAtoms';
import {
  aiDrawerWidthAtom,
  consoleOpenAtom,
  editorBoundsAtom,
  floatingPanelsAtom,
  focusModeAtom,
  openPanelsAtom,
  panelWidthsAtom,
  rightDockedPanelsAtom,
  runsDrawerOpenAtom,
  type EditorBounds,
} from '../../state/layoutAtoms';
import { consolePanelLayout, fitDockedPanels, type DockedPanelPlacement } from '../../utils/panelLayout';
import { isDialogPanel, type PanelId } from '../panels/panelRegistry';

/** A docked panel's width when the user has not set one. */
export const DEFAULT_PANEL_WIDTH = 340;
const RUNS_DRAWER_WIDTH = 380;
const COMMENTS_DRAWER_WIDTH = 320;
/** The dock/float toolbar beside each docked panel. */
const PANEL_TOOLBAR_WIDTH = 32;

export interface ShellLayout {
  bounds: EditorBounds;
  /** Width the right-hand drawers (runs, AI, comments) take from the editor area. */
  reservedDrawerWidth: number;
  /** Docked panels that fit, with their width and offset from their edge. */
  docked: DockedPanelPlacement<PanelId>[];
  /** Floating panels, in the order they were opened; empty when no room is left for one. */
  floating: PanelId[];
  /** Open panels that show themselves as a dialog. */
  dialogs: PanelId[];
  console: {
    open: boolean;
    /** The console takes the full width and the panels and drawers beside it step out of sight. */
    exclusive: boolean;
    leftInset: number;
    rightInset: number;
    /** Width left for the canvas controls. */
    width: number;
  };
}

export const shellLayoutAtom = atom<ShellLayout>(get => {
  const bounds = get(editorBoundsAtom);
  const open = get(openPanelsAtom);
  const floats = get(floatingPanelsAtom);
  const widths = get(panelWidthsAtom);
  const rightDocked = get(rightDockedPanelsAtom);
  const consoleOpen = get(consoleOpenAtom);

  const reservedDrawerWidth = Math.min(bounds.width,
    (get(runsDrawerOpenAtom) ? RUNS_DRAWER_WIDTH : 0)
    + get(aiDrawerWidthAtom)
    + (get(showCommentsAtom) ? COMMENTS_DRAWER_WIDTH : 0));
  const docked = fitDockedPanels(
    open.filter(id => !isDialogPanel(id) && !floats[id]).map(id => ({
      id, width: widths[id] ?? DEFAULT_PANEL_WIDTH, side: rightDocked[id] ? 'right' as const : 'left' as const,
    })),
    bounds.width, reservedDrawerWidth,
  );
  const inset = (side: 'left' | 'right') => docked
    .filter(panel => panel.side === side)
    .reduce((total, panel) => total + panel.width + PANEL_TOOLBAR_WIDTH, 0);
  const consoleLayout = consolePanelLayout(consoleOpen, get(focusModeAtom), bounds.width,
    inset('left'), reservedDrawerWidth + inset('right'));
  const roomToFloat = bounds.width - reservedDrawerWidth >= Math.min(280, bounds.width);

  return {
    bounds,
    reservedDrawerWidth,
    docked,
    floating: roomToFloat ? open.filter(id => !isDialogPanel(id) && Boolean(floats[id])) : [],
    dialogs: open.filter(isDialogPanel),
    console: { open: consoleOpen, ...consoleLayout },
  };
});
