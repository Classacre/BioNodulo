// Position edits that move several nodes at once: the arrange command and
// wrapping nodes in a group. Sizes come from the caller, which knows what React
// Flow measured.
import type { WorkflowEdge, WorkflowNode } from '../../../types';
import { packLayout } from '../../../utils/packLayout';
import { isIOPanelNode } from '../../../utils/subgraphView';

export type SizeOf = (node: WorkflowNode) => { width: number; height: number };

/**
 * Arrange the top-level nodes: each connected part laid out left to right,
 * the parts packed into the block that is largest in a frame of `aspect`
 * (width over height), starting where the arranged nodes started. Grouped nodes, groups, pinned
 * nodes and subgraph panels keep their place: dagre has no notion of parent
 * and child, and a pinned node does not move.
 */
export function arrangeNodes(nodes: WorkflowNode[], edges: WorkflowEdge[], sizeOf: SizeOf, aspect?: number): WorkflowNode[] {
  const layoutable = nodes.filter(n => !n.parentId && n.type !== 'group' && !n.ui?.pinned && !isIOPanelNode(n));
  if (!layoutable.length) return nodes;
  const items = layoutable.map(n => ({ id: n.id, ...sizeOf(n) }));
  const layoutableIds = new Set(layoutable.map(n => n.id));
  const links = edges
    .filter(e => layoutableIds.has(e.from.node) && layoutableIds.has(e.to.node))
    .map(e => ({ from: e.from.node, to: e.to.node }));
  const origin = {
    x: Math.min(...layoutable.map(n => n.position[0])),
    y: Math.min(...layoutable.map(n => n.position[1])),
  };
  const posById = packLayout(items, links, { aspect });
  return nodes.map(wn => {
    const p = posById.get(wn.id);
    return p ? { ...wn, position: [origin.x + p.x, origin.y + p.y] as [number, number] } : wn;
  });
}

export const GROUP_PAD = 30;
export const GROUP_HEADER = 26;

/**
 * Wrap the given top-level nodes in a new group node: a padded box around
 * their bounding box with room for a header label. The nodes keep their
 * absolute positions and gain a parentId; the group comes first, because React
 * Flow needs a parent before its children. Null when no node qualifies.
 */
export function groupAround(
  nodes: WorkflowNode[],
  ids: ReadonlySet<string>,
  sizeOf: SizeOf,
  group: { id: string; title: string; color: string },
): WorkflowNode[] | null {
  const members = nodes.filter(n => ids.has(n.id) && n.type !== 'group' && !n.parentId);
  if (members.length < 1) return null;
  let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
  for (const wn of members) {
    const { width, height } = sizeOf(wn);
    minX = Math.min(minX, wn.position[0]);
    minY = Math.min(minY, wn.position[1]);
    maxX = Math.max(maxX, wn.position[0] + width);
    maxY = Math.max(maxY, wn.position[1] + height);
  }
  const groupNode: WorkflowNode = {
    id: group.id,
    type: 'group',
    position: [Math.round(minX - GROUP_PAD), Math.round(minY - GROUP_PAD - GROUP_HEADER)],
    params: {},
    ui: {
      title: group.title,
      color: group.color,
      width: Math.round(maxX - minX + GROUP_PAD * 2),
      height: Math.round(maxY - minY + GROUP_PAD * 2 + GROUP_HEADER),
    },
  };
  const memberIds = new Set(members.map(n => n.id));
  return [groupNode, ...nodes.map(n => memberIds.has(n.id) ? { ...n, parentId: group.id } : n)];
}
