// The canvas edits ONE level at a time: the root workflow, or the embedded
// inner workflow of the subgraph node at the current nav path. The view of that
// level is namespaced (panel nodes and boundary edges included); every edit is
// made in view space and folded back into the root document through
// writeViewBack / writeLevelBack before it is handed up.
import { useCallback, useEffect, useMemo, useRef, type RefObject } from 'react';
import { useReactFlow } from '@xyflow/react';
import { useAtomValue, useSetAtom } from 'jotai';
import { useTranslation } from 'react-i18next';
import { toast } from '../../../state/notifications';
import {
  cacheViewport, enterSubgraphAtom, jumpToDepthAtom, navStackFor, readPanelPositions, subgraphNavAtom,
  type SubgraphNavLevel,
} from '../../../state/subgraphNav';
import type { ObjectInfo, WorkflowEdge, WorkflowNode } from '../../../types';
import { inputGathers } from '../../../utils/inputLinks';
import { convertSelectionToSubgraph, unpackSubgraph } from '../../../utils/subgraph';
import { deriveView, getInnerWorkflow, resolveLevel, viewPrefix, writeLevelBack, writeViewBack } from '../../../utils/subgraphView';
import { nodeMeta } from '../model/toGraphNode';

export interface Graph {
  nodes: WorkflowNode[];
  edges: WorkflowEdge[];
}

/** Latest values for callbacks that must not re-bind on every edit. */
export interface GraphRefs {
  /** The whole document. */
  root: RefObject<Graph>;
  /** Nodes and edges of the level on screen, in view space. */
  nodes: RefObject<WorkflowNode[]>;
  edges: RefObject<WorkflowEdge[]>;
  /** Nav path of the level on screen (raw inner node ids). */
  path: RefObject<string[]>;
}

interface SubgraphViewInput extends Graph {
  workflowId?: string;
  /** The catalogue, to tell whether an inner input of a subgraph takes several values. */
  objectInfo: ObjectInfo;
  onNodesChange: (nodes: WorkflowNode[]) => void;
  onEdgesChange: (edges: WorkflowEdge[]) => void;
  onPushHistory: () => void;
}

export interface SubgraphView {
  /** Nav levels above the one on screen, for the breadcrumb. */
  stack: SubgraphNavLevel[];
  path: string[];
  nodes: WorkflowNode[];
  edges: WorkflowEdge[];
  refs: GraphRefs;
  /** Fold an edited view graph back into the document and hand up the halves that changed. */
  emitView: (nodes: WorkflowNode[], edges: WorkflowEdge[]) => void;
  emitNodes: (nodes: WorkflowNode[]) => void;
  emitEdges: (edges: WorkflowEdge[]) => void;
  /** Hand up a document produced by a helper that works on the root (port wiring). */
  emitRoot: (graph: Graph) => void;
  enterSubgraphNode: (viewNodeId: string) => void;
  /** Leave levels until `depth` remain (0 is the root workflow). */
  jumpToNavDepth: (depth: number) => void;
  /** Wrap the given view nodes in one subgraph node, with ports for the edges that crossed the selection. */
  convertSelection: (viewNodeIds: Iterable<string>) => void;
  /** Dissolve a subgraph node back into its inner nodes, re-pointing its boundary wires. */
  unpackSubgraphNode: (viewNodeId: string) => void;
}

/**
 * Hands a new document up in the halves the tab takes, one at a time, so that
 * in between no link points at a node that is not there (the tab would drop it
 * as unusable and log an error, as for a damaged file). Links that go are
 * handed up before the nodes they leave, links that come after the nodes they
 * join; when both happen, the links that can stay go first. Only a half that
 * changed is handed up: an unchanged half would still be queued for history,
 * marked dirty and re-diffed by the collab bridge.
 */
export function handUpGraph(
  root: Graph, next: Graph, onNodes: (nodes: WorkflowNode[]) => void, onEdges: (edges: WorkflowEdge[]) => void,
): void {
  if (next.nodes === root.nodes) {
    if (next.edges !== root.edges) onEdges(next.edges);
    return;
  }
  if (next.edges === root.edges) {
    onNodes(next.nodes);
    return;
  }
  const before = new Set(root.nodes.map(node => node.id));
  const after = new Set(next.nodes.map(node => node.id));
  const between = (ids: Set<string>) => (edge: WorkflowEdge) => ids.has(edge.from.node) && ids.has(edge.to.node);
  const early = next.edges.filter(between(before));
  if (early.length === next.edges.length) {
    onEdges(next.edges);
    onNodes(next.nodes);
    return;
  }
  if (!root.edges.every(between(after))) onEdges(early);
  onNodes(next.nodes);
  onEdges(next.edges);
}

export function useSubgraphView({
  nodes, edges, workflowId, objectInfo, onNodesChange, onEdgesChange, onPushHistory,
}: SubgraphViewInput): SubgraphView {
  const { t } = useTranslation();
  const tRef = useRef(t); tRef.current = t;
  const catalogueRef = useRef(objectInfo); catalogueRef.current = objectInfo;
  const rf = useReactFlow();
  const navState = useAtomValue(subgraphNavAtom);
  const enterSubgraph = useSetAtom(enterSubgraphAtom);
  const jumpToDepth = useSetAtom(jumpToDepthAtom);
  const stack = useMemo(() => navStackFor(navState, workflowId ?? null), [navState, workflowId]);
  const navPath = useMemo(() => stack.map(l => l.nodeId), [stack]);
  const derived = useMemo(() => {
    let path = navPath;
    let view = deriveView(nodes, edges, path, readPanelPositions(workflowId ?? null, path) ?? undefined);
    // The path can dangle after an undo/delete removed its host subgraph:
    // fall back to the deepest prefix that still resolves.
    while (!view && path.length > 0) {
      path = path.slice(0, -1);
      view = deriveView(nodes, edges, path, readPanelPositions(workflowId ?? null, path) ?? undefined);
    }
    return { view: view!, path };
  }, [nodes, edges, navPath, workflowId]);
  // If the fallback above shortened the path, sync the nav atom once.
  useEffect(() => {
    if (workflowId && derived.path.length !== navPath.length) {
      jumpToDepth({ owner: workflowId, depth: derived.path.length });
    }
  }, [workflowId, derived.path.length, navPath.length, jumpToDepth]);

  const rootRef = useRef<Graph>({ nodes, edges }); rootRef.current = { nodes, edges };
  const nodesRef = useRef(derived.view.nodes); nodesRef.current = derived.view.nodes;
  const edgesRef = useRef(derived.view.edges); edgesRef.current = derived.view.edges;
  const pathRef = useRef(derived.path); pathRef.current = derived.path;
  const refs = useMemo<GraphRefs>(() => ({ root: rootRef, nodes: nodesRef, edges: edgesRef, path: pathRef }), []);

  // Write-back can prune parent-level edges when inner nodes (and with them
  // port entries) disappear, so both halves are folded together.
  const emitView = useCallback((nextViewNodes: WorkflowNode[], nextViewEdges: WorkflowEdge[]) => {
    const root = rootRef.current;
    handUpGraph(root, writeViewBack(root.nodes, root.edges, pathRef.current, nextViewNodes, nextViewEdges), onNodesChange, onEdgesChange);
  }, [onNodesChange, onEdgesChange]);
  const emitNodes = useCallback((nextViewNodes: WorkflowNode[]) => {
    emitView(nextViewNodes, edgesRef.current);
  }, [emitView]);
  const emitEdges = useCallback((nextViewEdges: WorkflowEdge[]) => {
    emitView(nodesRef.current, nextViewEdges);
  }, [emitView]);
  const emitRoot = useCallback((out: Graph) => {
    handUpGraph(rootRef.current, out, onNodesChange, onEdgesChange);
  }, [onNodesChange, onEdgesChange]);

  // The nav stack stores RAW inner ids; the canvas derives the namespaced view.
  const enterSubgraphNode = useCallback((viewNodeId: string) => {
    if (!workflowId) return;
    const path = pathRef.current;
    const wn = nodesRef.current.find(n => n.id === viewNodeId);
    if (!wn || wn.type !== 'subgraph') return;
    if (!getInnerWorkflow(wn)) {
      toast.warning(tRef.current('canvas.subgraphMissingEmbeddedWorkflow'));
      return;
    }
    cacheViewport(workflowId, path, rf.getViewport());
    enterSubgraph({
      owner: workflowId,
      level: {
        nodeId: wn.id.slice(viewPrefix(path).length),
        title: wn.ui?.title || wn.node_info?.display_name || tRef.current('canvas.subgraphFallbackName'),
      },
    });
  }, [workflowId, rf, enterSubgraph]);

  const jumpToNavDepth = useCallback((depth: number) => {
    if (!workflowId || depth === pathRef.current.length) return;
    cacheViewport(workflowId, pathRef.current, rf.getViewport());
    jumpToDepth({ owner: workflowId, depth });
  }, [workflowId, rf, jumpToDepth]);

  const convertSelection = useCallback((viewNodeIds: Iterable<string>) => {
    const path = pathRef.current;
    const prefix = viewPrefix(path);
    const level = resolveLevel(rootRef.current.nodes, rootRef.current.edges, path);
    if (!level) return;
    const selectedInner = Array.from(viewNodeIds).map(id => (id.startsWith(prefix) ? id.slice(prefix.length) : id));
    const result = convertSelectionToSubgraph(
      level.nodes, level.edges, selectedInner, tRef.current('canvas.subgraphFallbackName'),
    );
    if (!result) return;
    emitRoot(writeLevelBack(rootRef.current.nodes, rootRef.current.edges, path, result.nodes, result.edges));
    onPushHistory();
    toast.success(tRef.current('canvas.subgraphSelectionConverted'));
  }, [emitRoot, onPushHistory]);

  const unpackSubgraphNode = useCallback((viewNodeId: string) => {
    const path = pathRef.current;
    const prefix = viewPrefix(path);
    const level = resolveLevel(rootRef.current.nodes, rootRef.current.edges, path);
    if (!level) return;
    const hostId = viewNodeId.slice(prefix.length);
    const held = level.nodes.find(n => n.id === hostId);
    const inside = (held && getInnerWorkflow(held)?.nodes) ?? [];
    const gathers = (nodeId: string, input: string) => {
      const node = inside.find(n => n.id === nodeId);
      return inputGathers(node, node && nodeMeta(node, catalogueRef.current), input);
    };
    const result = unpackSubgraph(level.nodes, level.edges, hostId, gathers);
    if (!result) {
      toast.warning(tRef.current('canvas.subgraphMissingEmbeddedWorkflow'));
      return;
    }
    emitRoot(writeLevelBack(rootRef.current.nodes, rootRef.current.edges, path, result.nodes, result.edges));
    onPushHistory();
    toast.success(tRef.current('canvas.subgraphUnpacked'), result.droppedLinks
      ? { message: tRef.current('canvas.subgraphUnpackedPortWins', { count: result.droppedLinks }) }
      : undefined);
  }, [emitRoot, onPushHistory]);

  return {
    stack,
    path: derived.path,
    nodes: derived.view.nodes,
    edges: derived.view.edges,
    refs,
    emitView,
    emitNodes,
    emitEdges,
    emitRoot,
    enterSubgraphNode,
    jumpToNavDepth,
    convertSelection,
    unpackSubgraphNode,
  };
}
