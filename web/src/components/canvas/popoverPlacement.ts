// Where a popover that belongs to a node goes on the screen (the node's log,
// its comments): beside the node where there is room, inside the part of the
// canvas no panel covers, at the same size at every zoom. Given the boxes of
// the other nodes, it takes the first of those places that leaves them
// uncovered.

/** A box on screen in viewport pixels: the node, or the free part of the canvas. */
export interface PopoverAnchor {
  left: number;
  top: number;
  right: number;
  bottom: number;
}

/** A popover's size: as wide as `width` and at most `maxHeight` tall, and the smallest worth showing in a tight spot. */
export interface PopoverSize {
  width: number;
  maxHeight: number;
  minWidth: number;
  minHeight: number;
}

/** The log panel; below its smallest size it overlaps the node instead. */
export const LOG_POPOVER: PopoverSize = { width: 460, maxHeight: 320, minWidth: 300, minHeight: 140 };
const MARGIN = 12;
const GAP = 10;

/** Where the panel goes: its left edge, its top or (above a node) its bottom edge, and its size. */
export interface PopoverPlacement {
  left: number;
  top?: number;
  bottom?: number;
  width: number;
  maxHeight: number;
}

const clamp = (value: number, low: number, high: number) => Math.min(Math.max(low, value), high);

function overlaps(a: PopoverAnchor, b: PopoverAnchor): boolean {
  return a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;
}

/**
 * Beside the node (right, else left), else under or over it with the height
 * that is left, else beside it narrower; always inside the area. Of the places
 * where the whole panel fits, the first that covers none of `others` (the
 * boxes of the other nodes; a panel is at least its least height tall) wins;
 * when each covers one, the first. Only an area too small for any of these
 * makes the panel overlap the node. A node that has been panned out of the
 * area keeps its panel at the area's nearest edge.
 */
export function popoverPosition(
  anchor: PopoverAnchor,
  area: PopoverAnchor,
  viewportHeight = window.innerHeight,
  { width: WIDTH, maxHeight: MAX_HEIGHT, minWidth: MIN_WIDTH, minHeight: MIN_HEIGHT }: PopoverSize = LOG_POPOVER,
  others: readonly PopoverAnchor[] = [],
): PopoverPlacement {
  const minLeft = area.left + MARGIN;
  const minTop = area.top + MARGIN;
  const fullHeight = Math.max(MIN_HEIGHT, Math.min(MAX_HEIGHT, area.bottom - MARGIN - minTop));
  const besideTop = clamp(anchor.top, minTop, Math.max(minTop, area.bottom - MARGIN - fullHeight));
  const maxLeft = area.right - MARGIN;
  const rightRoom = maxLeft - (anchor.right + GAP);
  const leftRoom = anchor.left - GAP - minLeft;
  const width = Math.max(MIN_WIDTH, Math.min(WIDTH, area.right - area.left - 2 * MARGIN));
  const stackedLeft = clamp(anchor.left, minLeft, Math.max(minLeft, area.right - MARGIN - width));
  const belowRoom = area.bottom - MARGIN - (anchor.bottom + GAP);
  const aboveRoom = anchor.top - GAP - minTop;

  // Each place where the whole panel fits, in order of preference, with the
  // box it takes at its least height.
  const fits: Array<{ placement: PopoverPlacement; box: PopoverAnchor }> = [];
  const beside = (left: number) => ({
    placement: { left, top: besideTop, width: WIDTH, maxHeight: fullHeight },
    box: { left, top: besideTop, right: left + WIDTH, bottom: besideTop + MIN_HEIGHT },
  });
  if (rightRoom >= WIDTH) fits.push(beside(Math.max(minLeft, anchor.right + GAP)));
  if (leftRoom >= WIDTH) fits.push(beside(Math.min(maxLeft - WIDTH, anchor.left - GAP - WIDTH)));
  const below = () => {
    const top = Math.max(minTop, anchor.bottom + GAP);
    return {
      placement: { left: stackedLeft, top, width, maxHeight: Math.min(MAX_HEIGHT, area.bottom - MARGIN - top) },
      box: { left: stackedLeft, top, right: stackedLeft + width, bottom: top + MIN_HEIGHT },
    };
  };
  const above = () => {
    const bottomEdge = Math.min(area.bottom - MARGIN, anchor.top - GAP);
    return {
      placement: { left: stackedLeft, bottom: viewportHeight - bottomEdge, width, maxHeight: Math.min(MAX_HEIGHT, bottomEdge - minTop) },
      box: { left: stackedLeft, top: bottomEdge - MIN_HEIGHT, right: stackedLeft + width, bottom: bottomEdge },
    };
  };
  const stacked = belowRoom >= aboveRoom
    ? [belowRoom >= MIN_HEIGHT && below, aboveRoom >= MIN_HEIGHT && above]
    : [aboveRoom >= MIN_HEIGHT && above, belowRoom >= MIN_HEIGHT && below];
  for (const place of stacked) if (place) fits.push(place());
  if (fits.length > 0) {
    return (fits.find(fit => !others.some(other => overlaps(fit.box, other))) ?? fits[0]).placement;
  }

  const sideRoom = Math.max(rightRoom, leftRoom);
  if (sideRoom >= MIN_WIDTH) {
    return rightRoom >= leftRoom
      ? { left: anchor.right + GAP, top: besideTop, width: rightRoom, maxHeight: fullHeight }
      : { left: anchor.left - GAP - leftRoom, top: besideTop, width: leftRoom, maxHeight: fullHeight };
  }
  return {
    left: clamp(anchor.right + GAP, minLeft, Math.max(minLeft, area.right - MARGIN - width)),
    top: besideTop,
    width,
    maxHeight: fullHeight,
  };
}

/** Space kept between the selection toolbar and the canvas's edges. */
const TOOLBAR_MARGIN = 4;

/** How the selection toolbar moves from where React Flow puts it (centred above the selection), or that it hides. */
export interface ToolbarShift {
  dx: number;
  dy: number;
  hidden: boolean;
}

/**
 * Where the selection toolbar goes, all boxes in the same pixels: `placed`
 * is where React Flow puts it, centred above the selection (`selection`)
 * with a gap. It stays inside `area` (the canvas less the panels over it, so
 * neither the tab bar nor the rail cuts it): moved sideways to fit, and below
 * the selection when there is no room above. It never lies over `fields`
 * (a field being typed in): it takes the other side, else hides. It keeps off
 * `marks` (a frame's title, a node's comment badge) when one of its two
 * places does.
 */
export function toolbarPlacement(
  placed: PopoverAnchor,
  selection: PopoverAnchor,
  area: PopoverAnchor,
  fields: readonly PopoverAnchor[] = [],
  marks: readonly PopoverAnchor[] = [],
): ToolbarShift {
  const width = placed.right - placed.left;
  const height = placed.bottom - placed.top;
  const gap = Math.max(0, selection.top - placed.bottom);
  const left = clamp(placed.left, area.left + TOOLBAR_MARGIN, Math.max(area.left + TOOLBAR_MARGIN, area.right - TOOLBAR_MARGIN - width));
  const at = (top: number): PopoverAnchor => ({ left, top, right: left + width, bottom: top + height });
  const above = at(placed.top);
  const below = at(selection.bottom + gap);
  const inside = (box: PopoverAnchor) => box.top >= area.top + TOOLBAR_MARGIN && box.bottom <= area.bottom - TOOLBAR_MARGIN;
  const places = [above, below].filter(inside);
  const free = places.filter(box => !fields.some(field => overlaps(box, field)));
  const chosen = free.find(box => !marks.some(mark => overlaps(box, mark))) ?? free[0];
  if (chosen) return { dx: chosen.left - placed.left, dy: chosen.top - placed.top, hidden: false };
  if (places.length > 0) return { dx: 0, dy: 0, hidden: true };
  // No room above or below (a selection as tall as the canvas): along its top inside the canvas.
  const top = clamp(placed.top, area.top + TOOLBAR_MARGIN, Math.max(area.top + TOOLBAR_MARGIN, area.bottom - TOOLBAR_MARGIN - height));
  const box = at(top);
  if (fields.some(field => overlaps(box, field))) return { dx: 0, dy: 0, hidden: true };
  return { dx: box.left - placed.left, dy: box.top - placed.top, hidden: false };
}
