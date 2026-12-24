// Fitting a group frame to the nodes in it, for the "Fit frame to its nodes"
// command; loaded on its first use. Elsewhere a frame only grows (settleFrames).
import type { WorkflowNode } from '../../../types';
import { GROUP_HEADER, GROUP_PAD, type SizeOf } from './layout';

/** The least size the frame's resize handles allow (GroupNode). */
const MIN_WIDTH = 140;
const MIN_HEIGHT = 90;

/**
 * The nodes with each frame of `frameIds` set to the box a new group around
 * its nodes gets (groupAround). A frame without nodes and a pinned one stay as
 * they are; the same array when no frame changes.
 */
export function fitFrames(nodes: WorkflowNode[], frameIds: ReadonlySet<string>, sizeOf: SizeOf): WorkflowNode[] {
  let changed = false;
  const next = nodes.map(frame => {
    if (frame.type !== 'group' || !frameIds.has(frame.id) || frame.ui?.pinned) return frame;
    const boxes = nodes.filter(node => node.parentId === frame.id).map(node => ({ x: node.position[0], y: node.position[1], ...sizeOf(node) }));
    if (!boxes.length) return frame;
    const left = Math.min(...boxes.map(box => box.x));
    const top = Math.min(...boxes.map(box => box.y));
    const right = Math.max(...boxes.map(box => box.x + box.width));
    const bottom = Math.max(...boxes.map(box => box.y + box.height));
    const x = Math.round(left - GROUP_PAD);
    const y = Math.round(top - GROUP_PAD - GROUP_HEADER);
    const width = Math.max(MIN_WIDTH, Math.round(right - left + GROUP_PAD * 2));
    const height = Math.max(MIN_HEIGHT, Math.round(bottom - top + GROUP_PAD * 2 + GROUP_HEADER));
    if (x === frame.position[0] && y === frame.position[1] && width === frame.ui?.width && height === frame.ui?.height) return frame;
    changed = true;
    return { ...frame, position: [x, y] as [number, number], ui: { ...frame.ui, width, height } };
  });
  return changed ? next : nodes;
}
