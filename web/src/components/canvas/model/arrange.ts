// The arrange command: lays out the top-level nodes with dagre (through
// packLayout). It is a module of its own so that dagre loads the first time
// someone arranges, not with the canvas. Sizes come from the caller, which
// knows what React Flow measured.
import type { WorkflowEdge, WorkflowNode } from '../../../types';
import { packLayout } from '../../../utils/packLayout';
import { placementBounds, placementOverlaps, type PlacementRect } from '../../../utils/snippetPlacement';
import { isIOPanelNode } from '../../../utils/subgraphView';
import type { SizeOf } from './layout';

// The space packLayout keeps between the parts it packs, kept to what stays too.
const CLEARANCE = 60;

/**
 * How far `block` moves so that it lies on none of `obstacles`: not at all
 * when it is clear of them, else beside, below, left of or above all of them,
 * whichever is nearest.
 */
function clearOf(block: PlacementRect, obstacles: readonly PlacementRect[]): { dx: number; dy: number } {
  if (!obstacles.some(rect => placementOverlaps(block, rect, CLEARANCE))) return { dx: 0, dy: 0 };
  const all = placementBounds([...obstacles]);
  const moves = [
    { dx: all.x + all.width + CLEARANCE - block.x, dy: 0 },
    { dx: 0, dy: all.y + all.height + CLEARANCE - block.y },
    { dx: all.x - CLEARANCE - block.width - block.x, dy: 0 },
    { dx: 0, dy: all.y - CLEARANCE - block.height - block.y },
  ];
  return moves.reduce((best, move) => (Math.hypot(move.dx, move.dy) < Math.hypot(best.dx, best.dy) ? move : best));
}

/**
 * Arrange the top-level nodes: each connected part laid out left to right,
 * the parts packed into the block that is largest in a frame of `aspect`
 * (width over height), starting where the arranged nodes started. Grouped
 * nodes, groups, pinned nodes and subgraph panels keep their place: dagre has
 * no notion of parent and child, and a pinned node does not move. The block
 * lies clear of the frames, the nodes in them and the pinned nodes (subgraph
 * panels follow the nodes of their level).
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
  const packed = placementBounds(items.map(item => ({ ...item, ...posById.get(item.id)! })));
  const staying = nodes
    .filter(n => !layoutableIds.has(n.id) && !isIOPanelNode(n))
    .map(n => ({ x: n.position[0], y: n.position[1], ...sizeOf(n) }));
  const { dx, dy } = clearOf({ ...packed, x: origin.x + packed.x, y: origin.y + packed.y }, staying);
  return nodes.map(wn => {
    const p = posById.get(wn.id);
    return p ? { ...wn, position: [origin.x + p.x + dx, origin.y + p.y + dy] as [number, number] } : wn;
  });
}
