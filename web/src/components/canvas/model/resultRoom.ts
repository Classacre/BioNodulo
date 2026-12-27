// A step grows when a run leaves results on it, and would then cover the steps
// below it. So the canvas draws those lower for as long as the results are
// there. Only what is drawn moves: the workflow keeps its places, a run is no
// edit of it, and without the results every step is back where it was put.
// Once a person moves, adds or removes a step, the places on screen are the
// ones they see and work with, and all of them are written.
import type { WorkflowNode } from '../../../types';
import { GROUP_DEFAULT_SIZE } from '../../../utils/nodeColor';
import { isIOPanelNode } from '../../../utils/subgraphView';
import { GROUP_PAD } from './layout';

export interface StepSize {
  width: number;
  /** As drawn, results included. */
  height: number;
  /** Without its results. */
  rest: number;
}

/**
 * The space left between a step with results and the one below it. Always the
 * same: once the places are written, making room again moves nothing.
 */
const GAP = 16;
/** A step that starts this little above the end of another one stands below it all the same. */
const SLACK = 40;

interface Box extends StepSize {
  id: string;
  x: number;
  y: number;
  /** Pinned: it keeps its place. */
  fixed: boolean;
}

/** How far down each box moves so that none that grew, or moved, covers one that stood below it. */
function shifts(boxes: Box[]): Map<string, number> {
  const down = new Map<string, number>();
  if (!boxes.some(box => box.height > box.rest)) return down;
  const above: Box[] = [];
  for (const box of [...boxes].sort((a, b) => a.y - b.y)) {
    let dy = 0;
    if (!box.fixed) {
      for (const upper of above) {
        const moved = down.get(upper.id) ?? 0;
        if (!moved && upper.height <= upper.rest) continue;
        if (upper.x >= box.x + box.width || box.x >= upper.x + upper.width) continue;
        // One that lay on the other before the run as well: the person put it there.
        if (box.y < upper.y + upper.rest - SLACK) continue;
        dy = Math.max(dy, upper.y + moved + upper.height + GAP - box.y);
      }
    }
    if (dy > 0) down.set(box.id, Math.round(dy));
    above.push(box);
  }
  return down;
}

const drawn = new WeakMap<WorkflowNode, { dy: number; height: number | undefined; node: WorkflowNode }>();

/** `node` as drawn: the same object as long as it is drawn in the same place, so nothing is built anew. */
function drawnAt(node: WorkflowNode, dy: number, height: number | undefined): WorkflowNode {
  const known = drawn.get(node);
  if (known?.dy === dy && known.height === height) return known.node;
  const moved: WorkflowNode = {
    ...node,
    position: [node.position[0], node.position[1] + dy],
    ...(height !== undefined && { ui: { ...node.ui, height } }),
  };
  drawn.set(node, { dy, height, node: moved });
  return moved;
}

/** The nodes of a level where the canvas draws them; the same list when no result needs room. */
export function makeRoom(nodes: WorkflowNode[], sizeOf: (node: WorkflowNode) => StepSize): WorkflowNode[] {
  const frames = new Map<string, WorkflowNode[]>();
  for (const node of nodes) if (node.type === 'group') frames.set(node.id, []);
  const top: Box[] = [];
  const within = new Map<string, Box[]>();
  const pinned = (node: WorkflowNode) => Boolean(node.ui?.pinned);
  for (const node of nodes) {
    if (node.type === 'group' || isIOPanelNode(node)) continue;
    const box: Box = { id: node.id, x: node.position[0], y: node.position[1], fixed: pinned(node), ...sizeOf(node) };
    const members = node.parentId ? frames.get(node.parentId) : undefined;
    if (!members) {
      top.push(box);
      continue;
    }
    members.push(node);
    const boxes = within.get(node.parentId!);
    if (boxes) boxes.push(box); else within.set(node.parentId!, [box]);
  }

  const down = new Map<string, number>();
  const heights = new Map<string, number>();
  for (const frame of nodes) {
    if (frame.type !== 'group') continue;
    const boxes = within.get(frame.id) ?? [];
    const inside = shifts(boxes);
    for (const [id, dy] of inside) down.set(id, dy);
    const y = frame.position[1];
    const rest = frame.ui?.height ?? GROUP_DEFAULT_SIZE.height;
    let height = rest;
    if (boxes.some(box => box.height > box.rest)) {
      const end = Math.max(...boxes.map(box => box.y + (inside.get(box.id) ?? 0) + box.height));
      height = Math.max(rest, Math.round(end + GROUP_PAD - y));
      if (height > rest) heights.set(frame.id, height);
    }
    top.push({
      id: frame.id, x: frame.position[0], y, width: frame.ui?.width ?? GROUP_DEFAULT_SIZE.width, height, rest,
      // A pinned step in it would stay behind.
      fixed: pinned(frame) || frames.get(frame.id)!.some(pinned),
    });
  }
  for (const [id, dy] of shifts(top)) {
    down.set(id, dy);
    for (const member of frames.get(id) ?? []) down.set(member.id, (down.get(member.id) ?? 0) + dy);
  }
  if (down.size === 0 && heights.size === 0) return nodes;
  return nodes.map(node => (down.has(node.id) || heights.has(node.id)
    ? drawnAt(node, down.get(node.id) ?? 0, heights.get(node.id)) : node));
}

const samePlace = (a: WorkflowNode, b: WorkflowNode) => a.position[0] === b.position[0] && a.position[1] === b.position[1]
  && a.parentId === b.parentId && a.ui?.width === b.ui?.width && a.ui?.height === b.ui?.height;

/**
 * An edit made on the nodes as drawn, as it goes into the workflow. One that
 * moves, adds or removes a step writes the places on screen; any other (a
 * value, a link, a name) leaves the places of the workflow as they are.
 */
export function placesToWrite(next: WorkflowNode[], shown: WorkflowNode[], stored: WorkflowNode[]): WorkflowNode[] {
  if (shown === stored) return next;
  const before = new Map(shown.map((node, index) => [node.id, { shown: node, stored: stored[index] }]));
  const onlyContent = next.length === shown.length && next.every(node => {
    const was = before.get(node.id);
    return was !== undefined && samePlace(node, was.shown);
  });
  if (!onlyContent) return next;
  return next.map(node => {
    const was = before.get(node.id)!;
    if (node === was.shown) return was.stored;
    if (was.shown === was.stored) return node;
    const { height: _drawn, ...ui } = node.ui ?? {};
    const height = was.stored.ui?.height;
    return {
      ...node, position: was.stored.position,
      ...(node.type === 'group' && { ui: height === undefined ? ui : { ...ui, height } }),
    };
  });
}
