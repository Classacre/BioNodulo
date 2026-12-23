// Where the overlays that float over the canvas go (the minimap, the status
// pill, and with them the selection toolbar) once the shell has decided which
// of them a canvas of its size shows (canvasOverlays.ts). Pure functions over
// boxes in canvas pixels, loaded with the canvas's watcher and the selection
// toolbar, not with the editor.

import type { Box } from '../../utils/cameraPolicy';
import { overlaps } from '../../utils/canvasFreeArea';

/** React Flow's margin around a panel such as the minimap. */
export const MINIMAP_MARGIN = 15;
/** How far up and across the island can reach once a message opens it (its peek card). */
export const ISLAND_REACH = { width: 360, height: 150 } as const;
/**
 * How much of a frame's top is its header, where its title is pressed and
 * dragged, in canvas pixels. The panel rule's FRAME_TITLE_BAND
 * (canvasResizeWatch.ts) is the title's own band in flow units, so it shrinks
 * with the zoom; this reach does not: it holds that band up to a zoom of 40/28.
 */
export const FRAME_HEADER = 40;
/** The room the status pill keeps from what it slides past. */
const ISLAND_GAP = 8;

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
  /** Where it is now (default 'bottom'): it stays in a corner while that is free. */
  current?: MinimapPlace;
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
 * Where the minimap goes: a corner that lies over no node, the one it is in
 * first, then the bottom one, then the top one. With neither free, its bottom
 * corner over the nodes the person moved there, unless the canvas has just
 * changed under it (`keepOffNodes`) or what the person works on lies there:
 * then it folds away. It never lies over `focus`.
 */
export function minimapPlace(input: MinimapInput): MinimapPlace {
  const covers = (items: readonly Box[], place: 'bottom' | 'top') => {
    const box = minimapBox(input, place);
    return items.some(item => overlaps(item, box));
  };
  const taken = (place: 'bottom' | 'top') => covers(input.nodes, place) || covers(input.focus, place);
  if (input.current === 'top' && !taken('top')) return 'top';
  if (!taken('bottom')) return 'bottom';
  if (!taken('top')) return 'top';
  if (!input.keepOffNodes && !covers(input.focus, 'bottom')) return 'bottom';
  return 'folded';
}

export interface IslandInput {
  /** The resting pill's box where the shell puts it, before any shift. */
  pill: Box;
  /** How far it is shifted sideways now. */
  shift: number;
  /** The stretch of the canvas's bottom the pill may lie in: between the zoom buttons and the minimap's corner. */
  band: { left: number; right: number };
  /** The nodes on the canvas, and what the person works on, as for the minimap. */
  nodes: readonly Box[];
  focus: readonly Box[];
}

/**
 * How far the resting status pill slides sideways along the canvas's bottom:
 * it stays where it is while it covers nothing there; else it takes the
 * nearest place inside `band`, 8 px beside a node in its row, that covers no
 * node and no focus (a tie goes to the side it was on); with no such place it
 * stays where it is.
 */
export function islandPlace({ pill, shift, band, nodes, focus }: IslandInput): number {
  const at = (offset: number): Box => ({ ...pill, x: pill.x + offset });
  const blocked = (box: Box) => nodes.some(node => overlaps(node, box)) || focus.some(item => overlaps(item, box));
  const inBand = (box: Box) => box.x >= band.left && box.x + box.width <= band.right;
  // Where the shell puts it is in the band by its own rule.
  if (!blocked(at(shift)) && (shift === 0 || inBand(at(shift)))) return shift;
  const row = nodes.filter(node => node.y < pill.y + pill.height && pill.y < node.y + node.height);
  const candidates = [0, ...row.flatMap(node => [
    node.x - ISLAND_GAP - (pill.x + pill.width),
    node.x + node.width + ISLAND_GAP - pill.x,
  ])].filter(offset => inBand(at(offset)) && !blocked(at(offset)));
  let best: number | null = null;
  for (const offset of candidates) {
    const nearer = best === null || Math.abs(offset) < Math.abs(best)
      || (Math.abs(offset) === Math.abs(best) && Math.sign(offset) === Math.sign(shift) && Math.sign(best) !== Math.sign(shift));
    if (nearer) best = offset;
  }
  return best ?? shift;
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
