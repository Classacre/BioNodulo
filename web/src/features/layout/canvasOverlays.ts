// What lies over the canvas and when it gives way: the zoom buttons and the
// minimap in the bottom corners, the status island (the node count, the
// notification count and the messages) at the bottom. One rule, here:
//
//  - A canvas with too little room shows less: no minimap beside the island
//    on a narrow canvas, a smaller one on a compact canvas, neither the zoom
//    buttons nor the minimap on a very low one, and on a low canvas (a tall
//    console in a small window) no minimap and no node count.
//  - The minimap never lies over what the person works on (the node being
//    edited, the selection): it goes to the top corner when no node is
//    there, else it folds away. Nor does it come to lie over nodes because
//    the canvas changed (a panel opened, the console): only a move of the
//    view by the person puts nodes under it.
//  - The island steps aside while a field it would cover is being typed in.
//
// The shell turns the outcome into class names on its element
// (useShellLayout); the canvas tells it what the person works on
// (useCanvasOverlays).

import { atom } from 'jotai';
import type { Box } from '../../utils/cameraPolicy';
import { overlaps } from '../../utils/canvasFreeArea';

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

/** React Flow's margin around a panel such as the minimap. */
export const MINIMAP_MARGIN = 15;
/** How far up and across the island can reach once a message opens it (its peek card). */
export const ISLAND_REACH = { width: 360, height: 150 } as const;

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

/** Where the minimap is drawn: its usual bottom corner, the top corner on the same side, or folded away. */
export type MinimapPlace = 'bottom' | 'top' | 'folded';

export interface MinimapInput {
  /** The canvas's size and what panels lying over it cover of its sides. */
  width: number;
  height: number;
  insetRight: number;
  /** The minimap's size as drawn. */
  size: { width: number; height: number };
  /** What the person works on, in canvas pixels: it must stay clear. */
  focus: readonly Box[];
  /** The nodes on the canvas: the top corner is taken only where it lies over none of them. */
  nodes: readonly Box[];
  /** The canvas has just changed under the minimap: its usual corner too is kept only where it lies over no node. */
  keepOffNodes: boolean;
}

/** The box the minimap takes at `place` on a canvas. */
export function minimapBox({ width, height, insetRight, size }: Pick<MinimapInput, 'width' | 'height' | 'insetRight' | 'size'>, place: 'bottom' | 'top'): Box {
  return {
    x: width - insetRight - MINIMAP_MARGIN - size.width,
    y: place === 'bottom' ? height - MINIMAP_MARGIN - size.height : MINIMAP_MARGIN,
    width: size.width,
    height: size.height,
  };
}

/**
 * Where the minimap goes: its bottom corner unless it lies over what the
 * person works on there (or over any node, just after the canvas changed
 * under it); else the top corner where it lies over no node at all; else it
 * folds away.
 */
export function minimapPlace(input: MinimapInput): MinimapPlace {
  const covers = (items: readonly Box[], place: 'bottom' | 'top') => {
    const box = minimapBox(input, place);
    return items.some(item => overlaps(item, box));
  };
  if (!covers(input.focus, 'bottom') && !(input.keepOffNodes && covers(input.nodes, 'bottom'))) return 'bottom';
  if (!covers(input.focus, 'top') && !covers(input.nodes, 'top')) return 'top';
  return 'folded';
}

/**
 * Whether the island steps aside for a field being typed in (`field`, in the
 * canvas's pixels): when the field lies where the island is (`island`) or
 * where a message would open it, up and across from its bottom middle.
 */
export function islandYields(field: Box | null, island: Box | null): boolean {
  if (!field || !island) return false;
  const centre = island.x + island.width / 2;
  const bottom = island.y + island.height;
  const width = Math.max(island.width, ISLAND_REACH.width);
  const height = Math.max(island.height, ISLAND_REACH.height);
  return overlaps(field, { x: centre - width / 2, y: bottom - height, width, height });
}

export interface CanvasOverlayState {
  minimap: MinimapPlace;
  islandYields: boolean;
}

/** The overlays' answer to what the person works on now; written by the canvas, read by the shell. */
export const canvasOverlaysAtom = atom<CanvasOverlayState>({ minimap: 'bottom', islandYields: false });
