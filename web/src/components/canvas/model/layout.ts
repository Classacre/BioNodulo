// Position edits that move several nodes at once: the arrange command and
// wrapping nodes in a group. Sizes come from the caller, which knows what React
// Flow measured.
import type { WorkflowEdge, WorkflowNode } from '../../../types';
import { dagreLayout } from '../../../utils/dagreLayout';
import { isIOPanelNode } from '../../../utils/subgraphView';

export type SizeOf = (node: WorkflowNode) => { width: number; height: number };

/**
 * Lay out the top-level nodes left to right with dagre. Grouped nodes, groups
 * and subgraph panels keep their place: dagre has no notion of parent and child.
 */
export function arrangeNodes(nodes: WorkflowNode[], edges: WorkflowEdge[], sizeOf: SizeOf): WorkflowNode[] {
  const layoutable = nodes.filter(n => !n.parentId && n.type !== 'group' && !isIOPanelNode(n));
  const items = layoutable.map(n => ({ id: n.id, ...sizeOf(n) }));
  const layoutableIds = new Set(layoutable.map(n => n.id));
  const dagreEdges = edges
    .filter(e => layoutableIds.has(e.from.node) && layoutableIds.has(e.to.node))
    .map(e => ({ from: e.from.node, to: e.to.node }));
  const posById = dagreLayout(items, dagreEdges, { direction: 'LR' });
  return nodes.map(wn => {
    const p = posById.get(wn.id);
    return p ? { ...wn, position: [p.x, p.y] as [number, number] } : wn;
  });
}

const GROUP_PAD = 30;
const GROUP_HEADER = 26;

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
