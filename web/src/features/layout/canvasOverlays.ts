// What lies over the canvas: the zoom buttons and the minimap in the bottom
// corners, the status island (the node count, the notification count and the
// messages) at the bottom, and the selection toolbar. Here: which of them a
// canvas of its size shows. A canvas with too little room shows less: no
// minimap beside the island on a narrow canvas, a smaller one on a compact
// canvas, neither the zoom buttons nor the minimap on a very low one, and on a
// low canvas (a tall console in a small window) no minimap and no node count.
//
// Where they go is one rule, in canvasOverlayRule.ts (loaded with the canvas):
//  (a) never over the focus: the selection, the node being edited, the field typed in;
//  (b) at rest, the first free place of each overlay's list, kept while it stays free;
//  (c) nothing moves during a gesture; only the person's pan or zoom puts nodes under one;
//  (d) the zoom buttons stay put; what moves keeps off them and the minimap.
//
// The shell turns the outcome into class names and a CSS variable on its
// element (useShellLayout); the canvas tells it what the person works on
// (useCanvasOverlays).

import { atom } from 'jotai';
import type { MinimapPlace } from './canvasOverlayRule';

/** Below this the canvas has no room for the minimap beside the status island. */
const MINIMAP_MIN_WIDTH = 520;
/** Below this the minimap is drawn at three quarters of its size. */
const MINIMAP_FULL_MIN_WIDTH = 1000;
/** Below this the canvas is too low for the zoom buttons and the minimap. */
const CHROME_MIN_HEIGHT = 200;
/** Below this the minimap and the node count would lie on the nodes in view: they step aside. */
const OVERLAYS_MIN_HEIGHT = 440;
/** From this width on the status island sits in the middle of the canvas and still clears the minimap. */
const ISLAND_CENTRED_MIN_WIDTH = 700;
/** What the zoom buttons and the smaller minimap take of the canvas's bottom edge, with their margins. */
const CONTROLS_RESERVE = 48;
const MINIMAP_RESERVE = 182;

export interface CanvasChromeInput {
  /** The canvas's width less the panels lying over it, and its height. */
  freeWidth: number;
  height: number;
  /** What a panel lying over the left side covers. */
  insetLeft: number;
  /** The minimap setting, and whether the open workflow has no node (no map to draw). */
  showMinimap: boolean;
  canvasEmpty: boolean;
}

export interface CanvasChrome {
  /** No room for the minimap beside the island. */
  crowded: boolean;
  /** The minimap at three quarters of its size. */
  compact: boolean;
  /** Too low for the zoom buttons and the minimap. */
  short: boolean;
  /** Too low for the minimap and the node count. */
  low: boolean;
  /** Where the island's middle is, from the canvas's left edge, and how wide it may be. */
  islandCentre: number;
  islandWidth: number;
}

/** Which overlays a canvas of this size shows, and where the island sits. */
export function canvasChrome({ freeWidth, height, insetLeft, showMinimap, canvasEmpty }: CanvasChromeInput): CanvasChrome {
  const crowded = freeWidth < MINIMAP_MIN_WIDTH;
  const low = height < OVERLAYS_MIN_HEIGHT;
  // The island keeps to the middle of the canvas while that leaves the
  // minimap alone; on a narrower canvas it takes the space between the zoom
  // buttons and the minimap.
  const tight = freeWidth < ISLAND_CENTRED_MIN_WIDTH;
  const minimapShown = showMinimap && !canvasEmpty && !crowded && !low;
  const islandLeft = insetLeft + (tight ? CONTROLS_RESERVE : 0);
  const islandWidth = Math.max(0, freeWidth - (tight ? CONTROLS_RESERVE + (minimapShown ? MINIMAP_RESERVE : 0) : 0));
  return {
    crowded,
    compact: freeWidth < MINIMAP_FULL_MIN_WIDTH,
    short: height < CHROME_MIN_HEIGHT,
    low,
    islandCentre: islandLeft + islandWidth / 2,
    islandWidth,
  };
}

export interface CanvasOverlayState {
  minimap: MinimapPlace;
  islandYields: boolean;
  /** How far the resting status pill is moved sideways, in pixels. */
  islandShift: number;
}

/** The overlays' answer to what the person works on now; written by the canvas, read by the shell. */
export const canvasOverlaysAtom = atom<CanvasOverlayState>({ minimap: 'bottom', islandYields: false, islandShift: 0 });
