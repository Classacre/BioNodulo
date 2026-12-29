// React Flow's nodes and edges for the level on screen, reconciled from the
// workflow by identity. The node changes React Flow reports back (drags, helper
// lines, nudges) are handled by useNodeChanges.
import {
  useCallback, useEffect, useMemo, useReducer, useRef, useState,
  type Dispatch, type RefObject, type SetStateAction,
} from 'react';
import { applyEdgeChanges, type Edge as RFEdge, type EdgeChange, type Node as RFNode, type NodeChange } from '@xyflow/react';
import { getDefaultStore } from 'jotai';
import { useTranslation } from 'react-i18next';
import type { ObjectInfo, WorkflowEdge, WorkflowNode } from '../../../types';
import { drawnParams } from '../../../utils/paramVisibility';
import { boundaryEdgePort, isIOPanelNode, viewPrefix } from '../../../utils/subgraphView';
import {
  NO_PORTS, followReroutes, ioPanelPorts, toGraphNode, type ConnectedPorts, type GraphNodeOptions, type NodeModel,
} from '../model/toGraphNode';
import { edgeLookCache, toRfEdge, toRfNode } from '../model/rfElements';
import { canvasLowDetailAtom } from '../ZoomLod';
import type { CanvasSettings } from './useCanvasSettings';
import { useNodeChanges, type HelperLineState } from './useNodeChanges';
import type { SubgraphView } from './useSubgraphView';

// What each React Flow node and edge was built from, keyed by its `data`
// object: React Flow keeps that object when it copies a node or edge to set
// its selection or measurement, so the reconcile can tell an untouched element
// from one whose inputs changed. `handles` are the handles the node draws,
// `ends` the ones a link ends on.
const nodeSources = new WeakMap<object, {
  wn: WorkflowNode; key: string; settings: object; handles: ReadonlySet<string>; ends: readonly string[]; collapsed: boolean;
}>();
const NO_ENDS: readonly string[] = [];
const edgeSources = new WeakMap<object, { edge: WorkflowEdge; outType: string; muted: boolean; settings: object }>();
// The model of a workflow node depends on the node, the build options and
// which of its own ports have an edge; an edit rebuilds only the nodes it touched.
const modelCache = new WeakMap<WorkflowNode, { signature: string; options: object; model: NodeModel }>();

/** The workflow node a React Flow node was last built from. */
export function builtFrom(node: RFNode): WorkflowNode | undefined {
  return nodeSources.get(node.data)?.wn;
}

const NO_HANDLES: ReadonlySet<string> = new Set();

/**
 * The handles a tool node draws, as `in:<name>` and `out:<name>`: its ports,
 * and the parameters its body shows (collapsed, the linked ones on the header).
 */
function drawnHandles(model: NodeModel | undefined): ReadonlySet<string> {
  if (!model) return NO_HANDLES;
  const { graph } = model;
  const handles = new Set<string>();
  for (const port of [...graph.inputs, ...graph.headerInputs ?? []]) handles.add(`in:${port.name}`);
  for (const port of [...graph.outputs, ...graph.headerOutputs ?? []]) handles.add(`out:${port.name}`);
  const params = graph.collapsed ? graph.linkedParams
    : graph.paramLayers ? drawnParams(graph.paramLayers, graph.paramsExpanded).map(entry => entry.key) : [];
  for (const key of params) handles.add(`in:${key}`);
  return handles;
}

interface RfGraphInput {
  view: SubgraphView;
  objectInfo: ObjectInfo;
  settings: CanvasSettings;
  missingDependencyNodeIds?: Set<string>;
  snapToGrid: boolean;
  workflowId?: string;
  onPushHistory: () => void;
}

export interface RfGraph {
  nodes: RFNode[];
  edges: RFEdge[];
  nodesRef: RefObject<RFNode[]>;
  setNodes: Dispatch<SetStateAction<RFNode[]>>;
  setEdges: Dispatch<SetStateAction<RFEdge[]>>;
  /** `${nodeId}:${handle}` to the data type of that output or input. */
  outTypeByNodeOutput: ReadonlyMap<string, string>;
  inTypeByNodeInput: ReadonlyMap<string, string>;
  helperLines: HelperLineState;
  /** Nodes are being dragged. */
  dragging: boolean;
  onNodesChange: (changes: NodeChange[]) => void;
  onEdgesChange: (changes: EdgeChange[]) => void;
  onNodeDragStart: (event: MouseEvent | TouchEvent, node: RFNode, nodes: RFNode[]) => void;
  onNodeDragStop: () => void;
}

export function useRfGraph({
  view, objectInfo, settings, missingDependencyNodeIds, snapToGrid, workflowId, onPushHistory,
}: RfGraphInput): RfGraph {
  const { t, i18n } = useTranslation();
  const tRef = useRef(t); tRef.current = t;
  const language = i18n.language;
  const { nodes: viewNodes, edges: viewEdges, path } = view;
  const { defaultNodeShape, edgeType, edgeAnimated, edgeWidth, edgeArrows, linksHidden, paramDensity } = settings;

  // The connected input/output port keys once per edges change, so the node
  // build is O(nodes) instead of scanning all edges per node. The per-node
  // signature tells the reconcile whose ports an edge change touched.
  const connected = useMemo(() => {
    const inputs = new Set<string>();
    const outputs = new Set<string>();
    const portsByNode = new Map<string, string[]>();
    const note = (nodeId: string, port: string) => {
      const ports = portsByNode.get(nodeId);
      if (ports) ports.push(port); else portsByNode.set(nodeId, [port]);
    };
    for (const e of viewEdges) {
      inputs.add(`${e.to.node}:${e.to.input}`);
      outputs.add(`${e.from.node}:${e.from.output}`);
      note(e.to.node, `in:${e.to.input}`);
      note(e.from.node, `out:${e.from.output}`);
    }
    const signatures = new Map<string, string>();
    for (const [nodeId, ports] of portsByNode) signatures.set(nodeId, JSON.stringify(ports.sort()));
    return { ports: { inputs, outputs } satisfies ConnectedPorts, signatures, portsByNode };
  }, [viewEdges]);

  // Inputs shared by every node of the reconcile. A new object means every
  // node is rebuilt; the language is here so category labels and default
  // group titles follow a language switch.
  const fallbackTitle = t('canvas.nodeFallbackTitle');
  const buildOptions = useMemo<GraphNodeOptions & { language: string }>(
    () => ({ objectInfo, defaultShape: defaultNodeShape, fallbackTitle, language, paramDensity }),
    [objectInfo, defaultNodeShape, fallbackTitle, language, paramDensity],
  );

  // Each tool node's model, and the port type maps derived from the same
  // models, keyed on props (not node positions) so they do not churn during a drag.
  const graphModel = useMemo(() => {
    const models = new Map<string, NodeModel>();
    const outTypeByNodeOutput = new Map<string, string>();
    const inTypeByNodeInput = new Map<string, string>();
    const mutedNodes = new Set<string>();
    const reroutes = new Set<string>();
    for (const wn of viewNodes) {
      let ports = NO_PORTS;
      if (wn.type === 'reroute') reroutes.add(wn.id);
      if (isIOPanelNode(wn)) {
        ports = ioPanelPorts(wn);
      } else if (wn.type !== 'group') {
        const signature = connected.signatures.get(wn.id) ?? '';
        const cached = modelCache.get(wn);
        let model = cached?.signature === signature && cached.options === buildOptions ? cached.model : null;
        if (!model) {
          model = toGraphNode(wn, connected.ports, buildOptions);
          modelCache.set(wn, { signature, options: buildOptions, model });
        }
        models.set(wn.id, model);
        ports = model.ports;
        if (model.graph.muted) mutedNodes.add(wn.id);
      }
      for (const [name, type] of ports.inputs) inTypeByNodeInput.set(`${wn.id}:${name}`, type);
      for (const [name, type] of ports.outputs) outTypeByNodeOutput.set(`${wn.id}:${name}`, type);
    }
    if (reroutes.size) {
      followReroutes(outTypeByNodeOutput, viewEdges, reroutes);
      // A reroute's dots carry the type of the link through it, like the link.
      for (const id of reroutes) {
        const model = models.get(id);
        const through = outTypeByNodeOutput.get(`${id}:output`);
        if (!model || !through) continue;
        const { graph } = model;
        if ([...graph.inputs, ...graph.outputs].every(port => port.type === through)) continue;
        models.set(id, { ...model, graph: {
          ...graph,
          inputs: graph.inputs.map(port => ({ ...port, type: through })),
          outputs: graph.outputs.map(port => ({ ...port, type: through })),
        } });
      }
    }
    return { models, outTypeByNodeOutput, inTypeByNodeInput, mutedNodes };
  }, [viewNodes, viewEdges, connected, buildOptions]);

  const [rfNodes, setRfNodes] = useState<RFNode[]>([]);
  const rfNodesRef = useRef(rfNodes); rfNodesRef.current = rfNodes;
  const isDraggingRef = useRef(false);
  // A reconcile skipped mid-drag is re-run on drag stop even when the drag
  // moved nothing (and so emitted nothing that would re-run it).
  const reconcileSkippedRef = useRef(false);
  const [reconcileRequest, requestReconcile] = useReducer((n: number) => n + 1, 0);

  // Reconcile React Flow node state from props. Skipped mid-drag so a parent
  // re-render never stomps the in-flight drag position (React Flow owns
  // positions during a drag; we commit them on drag stop).
  //
  // Structural sharing: a node whose inputs did not change keeps its previous
  // React Flow object, so React Flow keeps its internal node and the memoized
  // BioNode does not re-render. A rebuilt node carries React Flow's previous
  // measurement: without it React Flow drops the handle bounds and hides the
  // node until the DOM has been measured again, and a field or a click inside
  // a hidden node loses its focus or its target. A node is measured afresh only
  // when that is what it needs: it was collapsed or expanded, or a link now
  // ends on a handle it did not draw before (the catalogue arrived, a hidden
  // parameter got a link). With the old bounds React Flow would look for that
  // handle among them, not find it and report error 008. A handle that comes
  // without a link (a row opened under "N more") changes the node's size, and
  // React Flow measures the node again by itself. Zoomed out, a body mounts the
  // connection points of its linked parameters only (ZoomLod), so a node
  // measured then has no bounds for the others: there, any new link end on a
  // node measures it afresh.
  //
  // Grouping (native sub-flows): a group is a `type: 'group'` node; children
  // reference it via `parentId`, and React Flow requires parents before children.
  useEffect(() => {
    if (isDraggingRef.current) {
      reconcileSkippedRef.current = true;
      return;
    }
    reconcileSkippedRef.current = false;
    // Read, not subscribed to: crossing the zoom threshold rebuilds no node.
    const zoomedOut = getDefaultStore().get(canvasLowDetailAtom);
    setRfNodes(prev => {
      const prevById = new Map(prev.map(n => [n.id, n]));
      const groupAbs = new Map<string, { x: number; y: number }>();
      for (const wn of viewNodes) {
        if (wn.type === 'group') groupAbs.set(wn.id, { x: wn.position[0], y: wn.position[1] });
      }
      const built: RFNode[] = viewNodes.map(wn => {
        const parent = wn.parentId && groupAbs.has(wn.parentId) ? groupAbs.get(wn.parentId)! : null;
        const missing = missingDependencyNodeIds?.has(wn.id) ?? false;
        // A reroute is drawn in the type it passes on, which can change while its own links do not.
        const through = wn.type === 'reroute' ? graphModel.outTypeByNodeOutput.get(`${wn.id}:output`) ?? '' : '';
        const key = JSON.stringify([missing, connected.signatures.get(wn.id) ?? '', parent && [parent.x, parent.y], through]);
        const previous = prevById.get(wn.id);
        const source = previous && nodeSources.get(previous.data);
        if (previous && source && source.wn === wn && source.key === key && source.settings === buildOptions) {
          return previous;
        }
        const model = graphModel.models.get(wn.id);
        const handles = drawnHandles(model);
        const collapsed = model?.graph.collapsed ?? false;
        const ends = connected.portsByNode.get(wn.id) ?? NO_ENDS;
        const node = toRfNode(wn, model?.graph ?? null, { parent, selected: previous?.selected ?? false, missing, t: tRef.current });
        nodeSources.set(node.data, { wn, key, settings: buildOptions, handles, ends, collapsed });
        // The handles a link ends on that this build draws were all drawn
        // (and measured) before. A group or a subgraph boundary panel is drawn
        // from its stored ports alone.
        const keepsBounds = source && source.collapsed === collapsed && (!model || ends.every(port =>
          (!handles.has(port) || source.handles.has(port)) && (!zoomedOut || source.ends.includes(port))));
        return previous?.measured && keepsBounds ? { ...node, measured: previous.measured } : node;
      });
      // Parents (groups) must come before their children.
      built.sort((a, b) => (a.type === 'group' ? 0 : 1) - (b.type === 'group' ? 0 : 1));
      return built.length === prev.length && built.every((node, index) => node === prev[index]) ? prev : built;
    });
  }, [viewNodes, connected, buildOptions, graphModel, missingDependencyNodeIds, reconcileRequest]);

  // Edges are local React Flow state (like nodes), reconciled from props but
  // carrying their own `selected` flag — a controlled flow only surfaces edge
  // select/remove via onEdgesChange, so a pure-derived array could never select
  // (which would break elevateEdgesOnSelect and Delete on a selected edge).
  const [rfEdges, setRfEdges] = useState<RFEdge[]>([]);
  const edgePrefix = viewPrefix(path);
  const edgeBuildSettings = useMemo(
    () => ({ edgeType, edgeAnimated, edgeWidth, edgeArrows, prefix: edgePrefix }),
    [edgeType, edgeAnimated, edgeWidth, edgeArrows, edgePrefix],
  );
  const edgeLooks = useMemo(() => edgeLookCache(edgeWidth, edgeArrows), [edgeWidth, edgeArrows]);
  const { outTypeByNodeOutput, inTypeByNodeInput, mutedNodes } = graphModel;
  useEffect(() => {
    setRfEdges(prev => {
      const prevById = new Map(prev.map(e => [e.id, e]));
      // An edge reaches React Flow once both of its handles are drawn: before
      // the catalogue has arrived a node has none, and React Flow would report
      // every edge as error 008 on every render until it had.
      const drawable = viewEdges.filter(edge => outTypeByNodeOutput.has(`${edge.from.node}:${edge.from.output}`)
        && inTypeByNodeInput.has(`${edge.to.node}:${edge.to.input}`));
      const built = drawable.map(edge => {
        const outType = outTypeByNodeOutput.get(`${edge.from.node}:${edge.from.output}`) || '';
        const muted = mutedNodes.has(edge.from.node);
        const previous = prevById.get(edge.id);
        const source = previous?.data && edgeSources.get(previous.data);
        if (previous && source && source.edge === edge && source.outType === outType && source.muted === muted
          && source.settings === edgeBuildSettings) {
          return previous;
        }
        const rfEdge = toRfEdge(edge, {
          outType,
          look: edgeLooks,
          pathType: edgeType,
          animated: edgeAnimated,
          selected: previous?.selected ?? false,
          // Derived boundary edges (IO panel <-> inner slot) are not draggable —
          // they move by rewiring the port, and are deleted via select+Delete.
          boundary: boundaryEdgePort(edge.id, edgeBuildSettings.prefix) !== null,
          muted,
        });
        edgeSources.set(rfEdge.data!, { edge, outType, muted, settings: edgeBuildSettings });
        return rfEdge;
      });
      return built.length === prev.length && built.every((edge, index) => edge === prev[index]) ? prev : built;
    });
  }, [viewEdges, outTypeByNodeOutput, inTypeByNodeInput, mutedNodes, edgeBuildSettings, edgeLooks, edgeType, edgeAnimated]);

  // Hidden links cannot be seen, so none of them stays selected for Delete to remove.
  useEffect(() => {
    if (!linksHidden) return;
    setRfEdges(prev => (prev.some(edge => edge.selected)
      ? prev.map(edge => (edge.selected ? { ...edge, selected: false } : edge))
      : prev));
  }, [linksHidden]);

  const onEdgesChange = useCallback((changes: EdgeChange[]) => {
    setRfEdges(prev => applyEdgeChanges(changes, prev));
  }, []);

  // A reconcile the drag held back is run now: the drop writes only what was
  // dragged, so a node someone else moved meanwhile is drawn where the
  // workflow has it. A drag that moved nothing emits nothing, so the copies an
  // Alt-drag showed are taken away the same way.
  const onDragEnd = useCallback((committed: boolean, shownCopies: boolean) => {
    if ((shownCopies && !committed) || reconcileSkippedRef.current) requestReconcile();
  }, []);
  const { helperLines, dragging, onNodesChange, onNodeDragStart, onNodeDragStop } = useNodeChanges({
    view, workflowId, snapToGrid, setRfNodes, isDraggingRef, onDragEnd, onPushHistory,
  });

  return {
    nodes: rfNodes,
    edges: rfEdges,
    nodesRef: rfNodesRef,
    setNodes: setRfNodes,
    setEdges: setRfEdges,
    outTypeByNodeOutput,
    inTypeByNodeInput: graphModel.inTypeByNodeInput,
    helperLines,
    dragging,
    onNodesChange,
    onEdgesChange,
    onNodeDragStart,
    onNodeDragStop,
  };
}
