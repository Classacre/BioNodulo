// The one way a node is made from the catalogue, whatever asked for it: the
// Nodes panel, the command palette, Quick Add, a drop on the canvas, a pasted
// file. It is as wide as its labels need to be read whole (within a limit;
// the width is stored, so it stays as made until resized), lands at the point
// asked for (the centre of the visible canvas when none is), moved aside to
// the nearest free spot so it never covers another node, and it can ask to
// become the selected node once the canvas shows it.
import { useLayoutEffect, type Dispatch, type SetStateAction } from 'react';
import { atom, getDefaultStore, useAtomValue } from 'jotai';
import type { Node as RFNode } from '@xyflow/react';
import type { FlowPoint } from '../../components/canvas/canvasModel';
import { settleFrames } from '../../components/canvas/model/groups';
import { contentNodeWidth, nodeTextMeasure } from '../../components/canvas/portLabels';
import { getSetting } from '../../settings/store';
import { getCanvasPlacementReader, newNodePosition } from '../../state/canvasViewport';
import type { NodeMetadata, Workflow, WorkflowEdge, WorkflowNode } from '../../types';
import { defaultsFor } from '../../utils';
import { NODE_WIDTH } from '../../utils/nodeLayout';
import { findFreePosition, linkedInputs, newNodeSize } from './placement';

export interface CreateNodeOptions {
  /** Top-left corner in flow coordinates; the centre of the visible canvas when left out. */
  position?: FlowPoint;
  /** Make it the only selected node once the canvas shows it. */
  select?: boolean;
  /** The title on its header; the node's display name when left out. */
  title?: string;
  /** Parameter values over the node's defaults. */
  params?: Record<string, unknown>;
}

// A node taller than this is placed with its top this far above the centre,
// so a long node starts in view rather than above it.
const CENTRE_LIFT = 80;

function shortId(): string {
  if (typeof crypto !== 'undefined' && crypto.randomUUID) return crypto.randomUUID().slice(0, 8);
  return Math.random().toString(16).slice(2, 10).padEnd(8, '0');
}

/** A fresh node id: `<type>_<8 hex characters>`, the form every added node gets. */
export function newNodeId(type: string): string {
  return `${type}_${shortId()}`;
}

export function createNodeFromMeta(meta: NodeMetadata, options: CreateNodeOptions = {}): WorkflowNode {
  const node: WorkflowNode = {
    id: newNodeId(meta.id),
    type: meta.id,
    position: [0, 0],
    params: { ...defaultsFor(meta), ...options.params },
    node_info: meta,
    ui: { title: options.title ?? meta.display_name },
  };
  const density = getSetting('bionodulo.canvas.paramDensity') === 'all' ? 'all' : 'compact';
  const width = contentNodeWidth(meta, node.params, nodeTextMeasure(), density);
  if (width > NODE_WIDTH) node.ui = { ...node.ui, width };
  const size = newNodeSize(node, meta);
  let desired = options.position;
  if (!desired) {
    const [x, y] = newNodePosition();
    desired = { x: x - size.width / 2, y: y - Math.min(size.height / 2, CENTRE_LIFT) };
  }
  const reader = getCanvasPlacementReader();
  const placed = reader
    ? findFreePosition(desired, size, reader.occupiedRects(), reader.visibleRect(), { grid: reader.snapGrid() })
    : { x: Math.round(desired.x), y: Math.round(desired.y) };
  node.position = [placed.x, placed.y];
  if (options.select) requestNodeSelection([node.id]);
  return node;
}

/** What adding to the open workflow needs from the shell. */
export interface ActiveWorkflowTarget {
  activeWorkflowRef: { current: Pick<Workflow, 'nodes' | 'edges'> };
  /** One undo step; false when the document it was meant for is no longer open. */
  commitHistoryPatch: (patch: Partial<Pick<Workflow, 'nodes' | 'edges'>>) => boolean;
}

/**
 * Adds nodes (and the edges between them and the graph) to the open workflow
 * as one undo step, each in the group frame it lands in. A refused add also
 * drops the request to select its nodes.
 */
export function addNodesToActiveWorkflow(
  target: ActiveWorkflowTarget,
  nodes: readonly WorkflowNode[],
  edges: readonly WorkflowEdge[] = [],
): boolean {
  const current = target.activeWorkflowRef.current;
  const next = settleFrames([...current.nodes, ...nodes], new Set(nodes.map(node => node.id)),
    node => newNodeSize(node, node.node_info, linkedInputs(edges, node.id)));
  const added = target.commitHistoryPatch(edges.length
    ? { nodes: next, edges: [...current.edges, ...edges] }
    : { nodes: next });
  if (!added) withdrawNodeSelection(nodes.map(node => node.id));
  return added;
}

// The nodes the latest add asked to select. The canvas applies the request
// when it shows every one of them; a later request replaces an earlier one.
const selectionRequestAtom = atom<readonly string[] | null>(null);

export function requestNodeSelection(ids: readonly string[]): void {
  getDefaultStore().set(selectionRequestAtom, ids.length ? [...ids] : null);
}

/** Drops the pending request if it names any of these nodes, which will not be added. */
function withdrawNodeSelection(ids: readonly string[]): void {
  const store = getDefaultStore();
  const request = store.get(selectionRequestAtom);
  if (request?.some(id => ids.includes(id))) store.set(selectionRequestAtom, null);
}

/**
 * Selects the requested nodes, and only them, in the render that first shows
 * them, before it is painted. React Flow draws selected nodes above the rest.
 */
export function useNodeSelectionRequest(nodes: readonly RFNode[], setNodes: Dispatch<SetStateAction<RFNode[]>>): void {
  const request = useAtomValue(selectionRequestAtom);
  useLayoutEffect(() => {
    if (!request) return;
    const shown = new Set(nodes.map(node => node.id));
    if (!request.every(id => shown.has(id))) return;
    getDefaultStore().set(selectionRequestAtom, null);
    const wanted = new Set(request);
    setNodes(current => current.map(node => (
      (node.selected ?? false) === wanted.has(node.id) ? node : { ...node, selected: wanted.has(node.id) }
    )));
  }, [request, nodes, setNodes]);
}
