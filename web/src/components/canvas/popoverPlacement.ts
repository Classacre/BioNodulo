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

