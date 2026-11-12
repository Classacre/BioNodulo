// Alignment helper-lines math, adapted from the official React Flow helper-lines
// example. Given the in-flight position change of the dragged node, it finds the
// nearest edge/center alignment with any other node (within `distance` px) and
// returns the guide-line coordinates plus a snapped position.
//
// It reads React Flow's internal node lookup, which already holds every node's
// absolute position and measured size, so a drag frame allocates nothing per
// node and grouped children align like any other node.
import type { InternalNode, NodePositionChange } from '@xyflow/react';

export interface HelperLinesResult {
  horizontal?: number;
  vertical?: number;
  snapPosition: { x?: number; y?: number };
}

export function getHelperLines(
  change: NodePositionChange,
  nodeLookup: ReadonlyMap<string, InternalNode>,
  distance = 5,
): HelperLinesResult {
  const result: HelperLinesResult = { snapPosition: { x: undefined, y: undefined } };
  const nodeA = nodeLookup.get(change.id);
  if (!nodeA || !change.position) return result;

  // The change is in the dragged node's parent frame; compare in absolute
  // coordinates and convert the snap back.
  const offsetX = nodeA.internals.positionAbsolute.x - nodeA.position.x;
  const offsetY = nodeA.internals.positionAbsolute.y - nodeA.position.y;
  const aW = nodeA.measured?.width ?? nodeA.width ?? 0;
  const aH = nodeA.measured?.height ?? nodeA.height ?? 0;
  const a = {
    left: change.position.x + offsetX,
    right: change.position.x + offsetX + aW,
    top: change.position.y + offsetY,
    bottom: change.position.y + offsetY + aH,
    width: aW,
    height: aH,
  };

  let vDist = distance;
  let hDist = distance;
  let snapX: number | undefined;
  let snapY: number | undefined;

  for (const nodeB of nodeLookup.values()) {
    // Skip self, and the dragged node's own children, which move with it.
    if (nodeB.id === nodeA.id || nodeB.parentId === nodeA.id || nodeB.hidden) continue;
    const bW = nodeB.measured?.width ?? nodeB.width ?? 0;
    const bH = nodeB.measured?.height ?? nodeB.height ?? 0;
    const bLeft = nodeB.internals.positionAbsolute.x;
    const bTop = nodeB.internals.positionAbsolute.y;
    const b = { left: bLeft, right: bLeft + bW, top: bTop, bottom: bTop + bH };

    // Vertical guides (align on X).
    const leftLeft = Math.abs(a.left - b.left);
    if (leftLeft < vDist) { snapX = b.left; result.vertical = b.left; vDist = leftLeft; }
    const rightRight = Math.abs(a.right - b.right);
    if (rightRight < vDist) { snapX = b.right - a.width; result.vertical = b.right; vDist = rightRight; }
    const leftRight = Math.abs(a.left - b.right);
    if (leftRight < vDist) { snapX = b.right; result.vertical = b.right; vDist = leftRight; }
    const rightLeft = Math.abs(a.right - b.left);
    if (rightLeft < vDist) { snapX = b.left - a.width; result.vertical = b.left; vDist = rightLeft; }

    // Horizontal guides (align on Y).
    const topTop = Math.abs(a.top - b.top);
    if (topTop < hDist) { snapY = b.top; result.horizontal = b.top; hDist = topTop; }
    const bottomTop = Math.abs(a.bottom - b.top);
    if (bottomTop < hDist) { snapY = b.top - a.height; result.horizontal = b.top; hDist = bottomTop; }
    const bottomBottom = Math.abs(a.bottom - b.bottom);
    if (bottomBottom < hDist) { snapY = b.bottom - a.height; result.horizontal = b.bottom; hDist = bottomBottom; }
    const topBottom = Math.abs(a.top - b.bottom);
    if (topBottom < hDist) { snapY = b.bottom; result.horizontal = b.bottom; hDist = topBottom; }
  }

  if (snapX !== undefined) result.snapPosition.x = snapX - offsetX;
  if (snapY !== undefined) result.snapPosition.y = snapY - offsetY;
  return result;
}
