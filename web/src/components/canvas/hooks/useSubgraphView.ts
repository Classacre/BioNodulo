// The canvas edits ONE level at a time: the root workflow, or the embedded
// inner workflow of the subgraph node at the current nav path. The view of that
// level is namespaced (panel nodes and boundary edges included); every edit is
// made in view space and folded back into the root document through
// writeViewBack before it is handed up.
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
import { notifyCodeLoadFailure } from '../../../utils/codeLoadNotice';
import { deriveView, getInnerWorkflow, viewPrefix, writeViewBack } from '../../../utils/subgraphView';
import type { RegroupHost } from './regroup';
import { useResultRoom } from './useResultRoom';

export interface Graph {
  nodes: WorkflowNode[];
  edges: WorkflowEdge[];
}

/** Latest values for callbacks that must not re-bind on every edit. */
export interface GraphRefs {
  /** The whole document. */
  root: RefObject<Graph>;
  /** Nodes and edges of the level on screen, in view space; the nodes where they are drawn (useResultRoom). */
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
  workflowId?: string;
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
  const workflowIdRef = useRef(workflowId); workflowIdRef.current = workflowId;
  const rf = useReactFlow();
  const navState = useAtomValue(subgraphNavAtom);
  const enterSubgraph = useSetAtom(enterSubgraphAtom);
  const jumpToDepth = useSetAtom(jumpToDepthAtom);
  const stack = useMemo(() => navStackFor(navState, workflowId ?? null), [navState, workflowId]);
  const navPath = useMemo(() => stack.map(l => l.nodeId), [stack]);
  const derived = useMemo(() => {
    let path = navPath;
    let view = deriveView(nodes, edges, path, readPanelPositions(workflowId ?? null, path) ?? undefined, objectInfo);
    // The path can dangle after an undo/delete removed its host subgraph:
    // fall back to the deepest prefix that still resolves.
    while (!view && path.length > 0) {
      path = path.slice(0, -1);
      view = deriveView(nodes, edges, path, readPanelPositions(workflowId ?? null, path) ?? undefined, objectInfo);
    }
    return { view: view!, path };
  }, [nodes, edges, navPath, workflowId, objectInfo]);
  // If the fallback above shortened the path, sync the nav atom once.
  useEffect(() => {
    if (workflowId && derived.path.length !== navPath.length) {
      jumpToDepth({ owner: workflowId, depth: derived.path.length });
    }
  }, [workflowId, derived.path.length, navPath.length, jumpToDepth]);

  const { shown, toWrite } = useResultRoom(derived.view.nodes, workflowId ?? '', derived.path);
  const rootRef = useRef<Graph>({ nodes, edges }); rootRef.current = { nodes, edges };
  const nodesRef = useRef(shown); nodesRef.current = shown;
  const edgesRef = useRef(derived.view.edges); edgesRef.current = derived.view.edges;
  const pathRef = useRef(derived.path); pathRef.current = derived.path;
  const refs = useMemo<GraphRefs>(() => ({ root: rootRef, nodes: nodesRef, edges: edgesRef, path: pathRef }), []);

  // Write-back can prune parent-level edges when inner nodes (and with them
  // port entries) disappear, so both halves are folded together.
  const emitView = useCallback((nextViewNodes: WorkflowNode[], nextViewEdges: WorkflowEdge[]) => {
    const root = rootRef.current;
    handUpGraph(root, writeViewBack(root.nodes, root.edges, pathRef.current, toWrite(nextViewNodes), nextViewEdges), onNodesChange, onEdgesChange);
  }, [toWrite, onNodesChange, onEdgesChange]);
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

  // Both load on first use, and act only while the tab they were asked for in is still on screen.
  const regroup = useCallback((act: (unit: typeof import('./regroup'), host: RegroupHost) => void) => {
    const asked = workflowIdRef.current;
    const path = pathRef.current;
    void import('./regroup').then(unit => {
      if (workflowIdRef.current !== asked) return;
      act(unit, { root: rootRef.current, path, objectInfo: catalogueRef.current, emitRoot, onPushHistory, t: tRef.current });
    }, notifyCodeLoadFailure);
  }, [emitRoot, onPushHistory]);
  const convertSelection = useCallback((viewNodeIds: Iterable<string>) => {
    const { length } = viewPrefix(pathRef.current);
    const ids = Array.from(viewNodeIds, id => id.slice(length));
    regroup((unit, host) => unit.convertSelection(host, ids));
  }, [regroup]);
  const unpackSubgraphNode = useCallback((viewNodeId: string) => {
    const id = viewNodeId.slice(viewPrefix(pathRef.current).length);
    regroup((unit, host) => unit.unpackSubgraphNode(host, id));
  }, [regroup]);

  return {
    workflowId,
    stack,
    path: derived.path,
    nodes: shown,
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
