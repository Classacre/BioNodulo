// What a group frame does with the nodes in it when it, or they, are deleted
// or moved. Positions are absolute, as the workflow stores them.
import type { WorkflowNode } from '../../../types';
import type { SizeOf } from './layout';
import { GROUP_HEADER, GROUP_PAD } from './layout';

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

/**
 * After nodes moved: a node that was dropped with less than half of its area
 * on its frame leaves the frame; a frame grows (never shrinks) to hold its
 * nodes with the padding a new group gets.
 */
export function settleFrames(nodes: readonly WorkflowNode[], moved: ReadonlySet<string>, sizeOf: SizeOf): WorkflowNode[] {
  const byId = new Map(nodes.map(node => [node.id, node]));
  const frameRect = (frame: WorkflowNode) => ({
    x: frame.position[0], y: frame.position[1], width: frame.ui?.width ?? 320, height: frame.ui?.height ?? 200,
  });
  const released = new Set<string>();
  for (const id of moved) {
    const node = byId.get(id);
    const frame = node?.parentId ? byId.get(node.parentId) : undefined;
    if (!node || frame?.type !== 'group') continue;
    const size = sizeOf(node);
    const box = frameRect(frame);
    const overlapW = Math.max(0, Math.min(node.position[0] + size.width, box.x + box.width) - Math.max(node.position[0], box.x));
    const overlapH = Math.max(0, Math.min(node.position[1] + size.height, box.y + box.height) - Math.max(node.position[1], box.y));
    if (overlapW * overlapH < (size.width * size.height) / 2) released.add(id);
  }
  const settled = nodes.map(node => (released.has(node.id) ? withoutParent(node) : node));
  const frames = new Set(settled.filter(node => node.parentId && moved.has(node.id)).map(node => node.parentId!));
  if (!frames.size) return released.size ? settled : [...nodes];
  return settled.map(frame => {
    if (!frames.has(frame.id) || frame.type !== 'group') return frame;
    const members = settled.filter(node => node.parentId === frame.id);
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
