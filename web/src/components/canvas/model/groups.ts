// What a group frame does with the nodes in it when it, or they, are deleted
// or moved, and which frame a node moved or added belongs to. Positions are
// absolute, as the workflow stores them.
import type { WorkflowNode } from '../../../types';
import { isIOPanelNode } from '../../../utils/subgraphView';
import type { SizeOf } from './layout';
import { GROUP_HEADER, GROUP_PAD } from './layout';
import { GROUP_DEFAULT_SIZE } from '../../../utils/nodeColor';

export interface DeletionPlan {
  /** Nodes to remove. */
  gone: Set<string>;
  /** Selected nodes that stay because they are pinned. */
  keptPinned: string[];
  /** Nodes that stay while their frame goes: they leave the frame. */
  released: Set<string>;
}

/**
 * Which nodes a delete of `selected` removes. A pinned node stays. A frame
 * selected without any of its nodes goes alone and its nodes stay where they
 * are; a frame selected with some of its nodes takes all of them along.
 */
export function deletionPlan(nodes: readonly WorkflowNode[], selected: ReadonlySet<string>): DeletionPlan {
  const pinned = (node: WorkflowNode | undefined) => Boolean(node?.ui?.pinned);
  const byId = new Map(nodes.map(node => [node.id, node]));
  const gone = new Set<string>();
  const keptPinned: string[] = [];
  for (const id of selected) {
    const node = byId.get(id);
    if (!node) continue;
    if (pinned(node)) keptPinned.push(id); else gone.add(id);
  }
  const released = new Set<string>();
  for (const frame of nodes) {
    if (frame.type !== 'group' || !gone.has(frame.id)) continue;
    const members = nodes.filter(node => node.parentId === frame.id);
    const withContents = members.some(node => selected.has(node.id));
    for (const member of members) {
      if (withContents && !pinned(member)) gone.add(member.id);
      else released.add(member.id);
    }
  }
  return { gone, keptPinned, released };
}

/**
 * What a cut of `selected` takes away: unlike a delete, a frame selected on
 * its own takes the nodes in it along (pinned ones stay, as always), so the
 * copy can hold exactly what goes. `asked` is what to ask the delete for.
 */
export function cutPlan(nodes: readonly WorkflowNode[], selected: Iterable<string>): DeletionPlan & { asked: Set<string> } {
  const asked = new Set(selected);
  for (const node of nodes) if (node.parentId && asked.has(node.parentId)) asked.add(node.id);
  return { ...deletionPlan(nodes, asked), asked };
}

/** The nodes without `gone`, the nodes in a removed frame taken out of it. */
export function applyDeletion(nodes: readonly WorkflowNode[], gone: ReadonlySet<string>): WorkflowNode[] {
  return nodes
    .filter(node => !gone.has(node.id))
    .map(node => (node.parentId && gone.has(node.parentId) ? withoutParent(node) : node));
}

export function withoutParent(node: WorkflowNode): WorkflowNode {
  const { parentId: _parentId, ...rest } = node;
  return rest;
}

const frameRect = (frame: WorkflowNode) => ({
  x: frame.position[0], y: frame.position[1], width: frame.ui?.width ?? GROUP_DEFAULT_SIZE.width, height: frame.ui?.height ?? GROUP_DEFAULT_SIZE.height,
});

/**
 * After nodes moved or were added (`moved`), the frame each of them belongs
 * to follows where it is: the innermost frame (the smallest of those that
 * cover at least half of it), or none. A node whose frame moved as well (it
 * was carried along, or it is pinned and stayed where it was) keeps that frame
 * while at least half of it is still on it. A frame grows (never shrinks) to
 * hold the nodes that moved into or within it, with the padding a new group
 * gets. Frames themselves and subgraph boundary panels join no frame.
 */
export function settleFrames(nodes: readonly WorkflowNode[], moved: ReadonlySet<string>, sizeOf: SizeOf): WorkflowNode[] {
  const frames = nodes.filter(node => node.type === 'group');
  if (!frames.length) return [...nodes];
  const byId = new Map(nodes.map(node => [node.id, node]));
  const area = (frame: WorkflowNode) => frameRect(frame).width * frameRect(frame).height;
  const toSettle = new Set(moved);
  for (const node of nodes) if (node.parentId && moved.has(node.parentId)) toSettle.add(node.id);

  const frameOf = new Map<string, string | undefined>();
  for (const id of toSettle) {
    const node = byId.get(id);
    if (!node || node.type === 'group' || isIOPanelNode(node)) continue;
    const size = sizeOf(node);
    const onFrame = (frame: WorkflowNode) => {
      const box = frameRect(frame);
      const overlapW = Math.max(0, Math.min(node.position[0] + size.width, box.x + box.width) - Math.max(node.position[0], box.x));
      const overlapH = Math.max(0, Math.min(node.position[1] + size.height, box.y + box.height) - Math.max(node.position[1], box.y));
      return overlapW * overlapH >= (size.width * size.height) / 2;
    };
    const current = node.parentId ? byId.get(node.parentId) : undefined;
    let next: WorkflowNode | undefined;
    if (current?.type === 'group' && moved.has(current.id) && onFrame(current)) {
      next = current;
    } else {
      // Of two frames of one size, the one drawn later lies on top.
      for (const frame of frames) if (onFrame(frame) && (!next || area(frame) <= area(next))) next = frame;
    }
    if (next?.id !== node.parentId) frameOf.set(id, next?.id);
  }
  const settled = frameOf.size
    ? nodes.map(node => {
      if (!frameOf.has(node.id)) return node;
      const parentId = frameOf.get(node.id);
      return parentId ? { ...node, parentId } : withoutParent(node);
    })
    : [...nodes];

  const grown = new Map<string, WorkflowNode[]>();
  for (const node of settled) {
    if (!node.parentId || !moved.has(node.id) || node.type === 'group') continue;
    const members = grown.get(node.parentId);
    if (members) members.push(node); else grown.set(node.parentId, [node]);
  }
  if (!grown.size) return settled;
  return settled.map(frame => {
    const members = grown.get(frame.id);
    if (!members || frame.type !== 'group') return frame;
    const box = frameRect(frame);
    let left = box.x, top = box.y, right = box.x + box.width, bottom = box.y + box.height;
    for (const member of members) {
      const size = sizeOf(member);
      left = Math.min(left, member.position[0] - GROUP_PAD);
      top = Math.min(top, member.position[1] - GROUP_PAD - GROUP_HEADER);
      right = Math.max(right, member.position[0] + size.width + GROUP_PAD);
      bottom = Math.max(bottom, member.position[1] + size.height + GROUP_PAD);
    }
    if (left === box.x && top === box.y && right === box.x + box.width && bottom === box.y + box.height) return frame;
    return {
      ...frame,
      position: [Math.round(left), Math.round(top)] as [number, number],
      ui: { ...frame.ui, width: Math.round(right - left), height: Math.round(bottom - top) },
    };
  });
}
