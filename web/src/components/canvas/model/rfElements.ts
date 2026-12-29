// React Flow nodes and edges built from the workflow nodes and edges of the
// level on screen. Pure: the reconcile in hooks/useRfGraph decides which
// elements to rebuild and keeps the rest.
import { MarkerType, type Edge as RFEdge, type Node as RFNode } from '@xyflow/react';
import type { CSSProperties } from 'react';
import type { TFunction } from 'i18next';
import type { WorkflowEdge, WorkflowNode } from '../../../types';
import { GROUP_DEFAULT_COLOR, GROUP_DEFAULT_SIZE } from '../../../utils/nodeColor';
import { typeColor } from '../../../utils/typeColors';
import { nodeCategoryDisplayLabel } from '../../../utils/nodeCategories';
import { IO_INPUTS_TYPE, isIOPanelNode } from '../../../utils/subgraphView';
import type { GraphNode } from '../canvasModel';

export interface RfNodeContext {
  /** Absolute position of the node's group, or null for a top-level node. */
  parent: { x: number; y: number } | null;
  selected: boolean;
  missing: boolean;
  t: TFunction;
}

/**
 * The React Flow node of a workflow node: a subgraph boundary panel, a group
 * (`graph` is null) or a tool node drawn by BioNode from `graph`.
 *
 * workflow.nodes stores ABSOLUTE positions; React Flow wants a grouped child's
 * position relative to its group, so it is converted here.
 */
export function toRfNode(wn: WorkflowNode, graph: GraphNode | null, { parent, selected, missing, t }: RfNodeContext): RFNode {
  const position = parent
    ? { x: wn.position[0] - parent.x, y: wn.position[1] - parent.y }
    : { x: wn.position[0], y: wn.position[1] };

  // Subgraph IO boundary panels (synthesized by deriveView — never
  // stored). Not deletable; their positions cache on drag stop.
  if (isIOPanelNode(wn)) {
    const kind = wn.type === IO_INPUTS_TYPE ? 'inputs' : 'outputs';
    const ports = Array.isArray(wn.params?.ports)
      ? wn.params.ports as { name: string; label?: string; type: string; connected: boolean }[]
      : [];
    const title = wn.params?.title ? String(wn.params.title) : kind;
    return {
      id: wn.id, type: 'subgraphIO', position, selected, deletable: false,
      style: { width: 200 },
      ariaLabel: title,
      data: { kind, ports },
    } satisfies RFNode;
  }

  if (!graph) {
    const w = wn.ui?.width ?? GROUP_DEFAULT_SIZE.width;
    const h = wn.ui?.height ?? GROUP_DEFAULT_SIZE.height;
    const title = wn.ui?.title ?? t('canvas.group.defaultName');
    return {
      id: wn.id, type: 'group', position, selected,
      width: w, height: h, style: { width: w, height: h },
      ariaLabel: title,
      data: { title, color: wn.ui?.color ?? GROUP_DEFAULT_COLOR },
    } satisfies RFNode;
  }

  // Fix the width; leave height to React Flow's DOM measurement unless the
  // node has an explicit (fixed/collapsed/reroute/resized) height (height > 0).
  const style: CSSProperties = graph.height > 0
    ? { width: graph.width, height: graph.height }
    : { width: graph.width };
  const node: RFNode = {
    // Set an explicit width (height stays auto-measured) so overlays that
    // read node.width — e.g. comment pins at the top-right corner — have a
    // stable value on the first render and don't jump once measured.
    id: graph.id, type: 'bio', position, selected, style, width: graph.width,
    // A pinned node keeps its place: React Flow neither drags nor nudges it.
    draggable: !graph.pinned,
    ariaLabel: graph.title,
    data: {
      g: graph,
      categoryLabel: nodeCategoryDisplayLabel(graph.category, t, t('nodeLibrary.otherCategory')),
      missingDependency: missing,
    },
  };
  // A node can be dragged out of its frame; the drop decides whether it stays in.
  if (parent) node.parentId = wn.parentId;
  return node;
}

export interface EdgeLook {
  style: CSSProperties;
  markerEnd?: RFEdge['markerEnd'];
}

/**
 * One style (and arrow marker) object per colour, shared by every edge of that
 * colour, so a rebuilt edge does not hand BioEdge a new style object. The
 * width is React Flow's stroke-width variable rather than a stroke-width, so
 * the stylesheet can draw a hovered or selected link wider than it.
 */
export function edgeLookCache(width: number, arrows: boolean): (stroke: string) => EdgeLook {
  const looks = new Map<string, EdgeLook>();
  return stroke => {
    let look = looks.get(stroke);
    if (!look) {
      look = {
        style: { stroke, ['--xy-edge-stroke-width' as string]: width },
        ...(arrows ? { markerEnd: { type: MarkerType.ArrowClosed, color: stroke, width: 18, height: 18 } } : {}),
      };
      looks.set(stroke, look);
    }
    return look;
  };
}

export interface RfEdgeOptions {
  /** Data type of the output the edge leaves from; it picks the colour. */
  outType: string;
  look: (stroke: string) => EdgeLook;
  pathType: string;
  animated: boolean;
  selected: boolean;
  /** A derived subgraph boundary edge: it moves by rewiring the port, not by dragging. */
  boundary: boolean;
  /** It leaves a muted node, so nothing flows along it. */
  muted: boolean;
}

export function toRfEdge(edge: WorkflowEdge, options: RfEdgeOptions): RFEdge {
  const look = options.look(typeColor(options.outType));
  return {
    id: edge.id,
    source: edge.from.node,
    target: edge.to.node,
    sourceHandle: edge.from.output,
    targetHandle: edge.to.input,
    selected: options.selected,
    animated: options.animated,
    reconnectable: !options.boundary,
    ...(options.muted ? { className: 'bio-edge-muted' } : {}),
    ariaLabel: `${edge.from.node} → ${edge.to.node}`,
    style: look.style,
    data: { pathType: options.pathType },
    ...(look.markerEnd ? { markerEnd: look.markerEnd } : {}),
  } satisfies RFEdge;
}
