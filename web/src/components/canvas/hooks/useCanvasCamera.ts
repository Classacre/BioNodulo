// Where the canvas looks: fits, framing a workflow once its nodes are measured,
// focusing a node, the camera a workflow or subgraph level opens with, and the
// conversions between the screen and the flow. While the view is locked, a
// fit, a focus or a zoom the user asks for leaves the camera alone and says
// so, offering to unlock, and a camera set from outside (an undo, following a
// collaborator) is not applied; opening a workflow still frames it.
import { useCallback, useEffect, useRef, type Dispatch, type RefObject, type SetStateAction } from 'react';
import {
  getViewportForBounds, useReactFlow, useStoreApi,
  type FitViewOptions, type Node as RFNode, type Viewport,
} from '@xyflow/react';
import i18n from '../../../i18n';
import { setSetting } from '../../../settings/store';
import { toast } from '../../../state/notifications';
import { readCachedViewport } from '../../../state/subgraphNav';
import type { WorkflowNode } from '../../../types';
import type { CanvasArea, FramePlacement, NodeBox } from '../canvasModel';
import {
  DEFAULT_VIEWPORT, FIT_ALL, FIT_NODE, fitPadding, fitPaddingPx, revealCamera, shouldFitOnOpen, type Box, type FrameCover,
} from '../../../utils/cameraPolicy';
import { builtFrom } from './useRfGraph';
import type { SubgraphView } from './useSubgraphView';

type SavedViewport = { x: number; y: number; scale: number };

/** A request to frame a workflow once its nodes are measured; see requestFrame below. */
interface FrameRequest {
  workflowId: string | null;
  /** The nodes the tab showed when the request was made: a frame waits until they are replaced. */
  staleNodes: WorkflowNode[] | null;
  /** Chooses the camera instead of a fit of every node. */
  place?: FramePlacement;
}

interface CameraInput {
  hostRef: RefObject<HTMLDivElement | null>;
  view: SubgraphView;
  rfNodesRef: RefObject<RFNode[]>;
  setRfNodes: Dispatch<SetStateAction<RFNode[]>>;
  workflowId?: string;
  /** Where the user left a workflow's root level last time. */
  savedViewport?: (workflowId: string) => SavedViewport | null;
  onLeaveWorkflow?: (workflowId: string, viewport: SavedViewport) => void;
  /** The "Lock viewport" setting. */
  locked: boolean;
}

/** Says the view is locked, with a way to unlock it; one toast however often it is asked. */
function sayLocked(): void {
  toast.info(i18n.t('canvas.viewLocked'), {
    id: 'canvas-view-locked',
    actions: [{ label: i18n.t('canvas.unlockView'), onClick: () => setSetting('bionodulo.viewportLocked', false), dismiss: true }],
  });
}

export function useCanvasCamera({
  hostRef, view, rfNodesRef, setRfNodes, workflowId, savedViewport, onLeaveWorkflow, locked,
}: CameraInput) {
  const rf = useReactFlow();
  const store = useStoreApi();
  const { refs, path } = view;
  const workflowIdRef = useRef(workflowId ?? null); workflowIdRef.current = workflowId ?? null;
  const lockedRef = useRef(locked); lockedRef.current = locked;

  // What lies over the canvas: panels over its sides in a narrow window, the
  // banners at the top, the status island at the bottom, and the zoom buttons
  // and the minimap in its bottom corners. A frame keeps clear of them.
  const coverage = useCallback((): FrameCover => {
    const host = hostRef.current;
    const box = host?.getBoundingClientRect();
    const style = host ? getComputedStyle(host) : null;
    const inset = (name: string) => {
      const value = parseFloat(style?.getPropertyValue(name) ?? '');
      return Number.isFinite(value) && value > 0 ? value : 0;
    };
    const clearance = (selector: string, edge: 'top' | 'bottom') => {
      const element = document.querySelector(selector)?.getBoundingClientRect();
      if (!box || !element || element.height <= 0) return 0;
      return (edge === 'top' ? Math.max(0, element.bottom - box.top) : Math.max(0, box.bottom - element.top)) + 12;
    };
    const corners = host && box
      ? Array.from(host.querySelectorAll('.react-flow__controls, .react-flow__minimap'), element => {
        const rect = element.getBoundingClientRect();
        return { x: rect.left - box.left, y: rect.top - box.top, width: rect.width, height: rect.height };
      })
      : [];
    return {
      width: box?.width || window.innerWidth,
      height: box?.height || window.innerHeight,
      edges: {
        top: clearance('.banner-stack', 'top'),
        bottom: clearance('.island', 'bottom'),
        left: inset('--left-panel-inset'),
        right: inset('--right-panel-inset'),
      },
      corners,
    };
  }, [hostRef]);

  // The padding of a fit of `boxes` (flow coordinates): see fitPadding.
  const framePadding = useCallback((ratio: number, boxes: readonly Box[] = []) => {
    const { minZoom } = store.getState();
    return fitPaddingPx(coverage(), ratio, boxes, { min: minZoom, max: FIT_ALL.maxZoom });
  }, [coverage, store]);

  // Width over height of what a fit leaves of the canvas: the shape Arrange packs a graph into.
  const frameAspect = useCallback((): number | undefined => {
    const cover = coverage();
    const padding = fitPadding(cover, FIT_ALL.padding);
    const width = cover.width - padding.left - padding.right;
    const height = cover.height - padding.top - padding.bottom;
    return width > 0 && height > 0 ? width / height : undefined;
  }, [coverage]);

  // Where the nodes are, as React Flow measured them; `ids` narrows it to those nodes.
  const measuredBoxes = useCallback((ids?: readonly string[]): Box[] => {
    const { nodeLookup } = store.getState();
    const boxes: Box[] = [];
    for (const id of ids ?? nodeLookup.keys()) {
      const internal = nodeLookup.get(id);
      const { width, height } = internal?.measured ?? {};
      if (!internal || internal.hidden || !width || !height) continue;
      boxes.push({ ...internal.internals.positionAbsolute, width, height });
    }
    return boxes;
  }, [store]);

  const visibleArea = useCallback((): CanvasArea => {
    const { width, height, edges } = coverage();
    return {
      left: edges.left,
      top: edges.top,
      width: Math.max(0, width - edges.left - edges.right),
      height: Math.max(0, height - edges.top - edges.bottom),
    };
  }, [coverage]);

  // React Flow queues a fit requested while no node is measured and runs it
  // when the first node appears, so a fit on an empty level is dropped here
  // instead of turning into a zoom jump on the next "add node".
  const fitView = useCallback((options?: FitViewOptions) => {
    if (refs.nodes.current.length === 0) return;
    if (lockedRef.current) {
      sayLocked();
      return;
    }
    rf.fitView({
      ...FIT_ALL,
      padding: framePadding(FIT_ALL.padding, measuredBoxes(options?.nodes?.map(node => node.id))),
      ...options,
      maxZoom: Math.min(options?.maxZoom ?? FIT_ALL.maxZoom, FIT_ALL.maxZoom),
    });
  }, [rf, refs, framePadding, measuredBoxes]);

  // Framing a workflow that was opened into a tab. A request names the
  // workflow and waits until the canvas shows its nodes, measured: the open
  // paths (import, template, a run's workflow, a followed collaborator, a tab
  // switch) ask before the new nodes exist, and a fit then would frame the
  // tab that was open before, or nothing. One request at a time; a camera
  // set on purpose (a saved one, a followed collaborator's) or a pan by the
  // user drops it, and an empty workflow is never fitted.
  const frameRequestRef = useRef<FrameRequest | null>(null);
  const tryFrame = useCallback(() => {
    const request = frameRequestRef.current;
    if (!request || request.workflowId !== workflowIdRef.current) return;
    if (request.staleNodes && refs.root.current.nodes === request.staleNodes) return;
    const levelNodes = refs.nodes.current;
    if (levelNodes.length === 0) {
      frameRequestRef.current = null;
      return;
    }
    // Ready when every node of the level has a React Flow node built from it,
    // that node is the one in React Flow's store, and it has been measured.
    const state = store.getState();
    const built = new Map(rfNodesRef.current.map(node => [node.id, node]));
    const shown: NodeBox[] = [];
    for (const wn of levelNodes) {
      const node = built.get(wn.id);
      if (!node || builtFrom(node) !== wn) return;
      const internal = state.nodeLookup.get(wn.id);
      if (!internal || internal.internals.userNode !== node) return;
      if (internal.hidden) continue;
      const { width, height } = internal.measured;
      if (!width || !height) return;
      const { x, y } = internal.internals.positionAbsolute;
      shown.push({ id: wn.id, type: wn.type, x, y, width, height });
    }
    frameRequestRef.current = null;
    if (shown.length === 0) return;
    const placed = request.place?.(shown, visibleArea());
    if (placed) {
      void rf.setViewport(placed);
      return;
    }
    const viewport = getViewportForBounds(
      rf.getNodesBounds(shown.map(box => box.id)), state.width, state.height, state.minZoom,
      Math.min(state.maxZoom, FIT_ALL.maxZoom), framePadding(FIT_ALL.padding, shown),
    );
    void rf.setViewport(viewport);
  }, [rf, store, refs, rfNodesRef, framePadding, visibleArea]);
  const requestFrame = useCallback((request: FrameRequest) => {
    frameRequestRef.current = request;
    tryFrame();
  }, [tryFrame]);
  const frameWorkflow = useCallback((id: string, place?: FramePlacement) => {
    requestFrame({ workflowId: id, staleNodes: refs.root.current.nodes, place });
  }, [requestFrame, refs]);
  // React Flow measures nodes in its store; a request is retried on every
  // store change and after every render until it lands.
  useEffect(() => store.subscribe(() => { if (frameRequestRef.current) tryFrame(); }), [store, tryFrame]);
  useEffect(() => { if (frameRequestRef.current) tryFrame(); });
  const dropFrameOnUserMove = useCallback((event: MouseEvent | TouchEvent | null) => {
    if (event) frameRequestRef.current = null;
  }, []);

  // Brings something just placed into sight with the least move (see
  // revealCamera); a locked view stays and says so when it is out of sight.
  const revealBox = useCallback((box: Box) => {
    const { minZoom } = store.getState();
    const target = revealCamera(coverage(), rf.getViewport(), box, minZoom);
    if (!target) return;
    if (lockedRef.current) {
      sayLocked();
      return;
    }
    frameRequestRef.current = null;
    void rf.setViewport(target, { duration: FIT_ALL.duration });
  }, [rf, store, coverage]);

  // The canvas changes size when a panel docks beside it, the console opens
  // or the window is resized. The view keeps its centre, so the part of the
  // graph the user was looking at stays in the middle of what is left. Where
  // a panel lies over the canvas (a narrow window) the graph stays where it
  // is on the screen instead, as it does when that panel opens. A frame that
  // is still waiting places the camera itself, and a locked view is left alone.
  useEffect(() => {
    const host = hostRef.current;
    if (!host || typeof ResizeObserver === 'undefined') return;
    const measure = () => {
      const { edges } = coverage();
      return { width: host.clientWidth, height: host.clientHeight, left: host.getBoundingClientRect().left, covered: edges.left > 0 || edges.right > 0 };
    };
    let last = measure();
    const observer = new ResizeObserver(() => {
      const next = measure();
      const dx = next.covered || last.covered ? last.left - next.left : (next.width - last.width) / 2;
      const dy = (next.height - last.height) / 2;
      const wasLaidOut = last.width > 0 && last.height > 0;
      last = next;
      if (!wasLaidOut || (!dx && !dy) || !next.width || !next.height || frameRequestRef.current || lockedRef.current) return;
      const { x, y, zoom } = rf.getViewport();
      void rf.setViewport({ x: x + dx, y: y + dy, zoom });
    });
    observer.observe(host);
    return () => observer.disconnect();
  }, [rf, hostRef, coverage]);

  // Select the node as well as frame it, so the node a message points at is
  // the one the toolbar and the keyboard act on. The frame leaves out the
  // docked side panels and the toast island, which sit over the canvas.
  const focusNode = useCallback((nodeId: string) => {
    const n = rf.getNode(nodeId);
    if (!n) return;
    // A node that is already part of the selection keeps the selection as it
    // is (Fit selection frames the first of several selected nodes).
    setRfNodes(ns => ns.some(node => node.id === nodeId && node.selected)
      ? ns
      : ns.map(node => (node.selected ?? false) === (node.id === nodeId)
        ? node
        : { ...node, selected: node.id === nodeId }));
    frameRequestRef.current = null;
    if (lockedRef.current) {
      sayLocked();
      return;
    }
    rf.fitView({ ...FIT_NODE, nodes: [{ id: nodeId }], padding: framePadding(FIT_NODE.padding) });
  }, [rf, setRfNodes, framePadding]);
  const zoomToActualSize = useCallback(() => {
    if (lockedRef.current) {
      sayLocked();
      return;
    }
    frameRequestRef.current = null;
    void rf.zoomTo(1, { duration: FIT_ALL.duration });
  }, [rf]);
  // The camera an undo step or a followed collaborator brings: a locked view
  // stays where it is, without a word, as the step itself is still undone.
  const setViewport = useCallback((vp: SavedViewport) => {
    if (lockedRef.current) return;
    frameRequestRef.current = null;
    rf.setViewport({ x: vp.x, y: vp.y, zoom: vp.scale });
  }, [rf]);
  const getViewport = useCallback((): SavedViewport => {
    const vp = rf.getViewport();
    return { x: vp.x, y: vp.y, scale: vp.zoom };
  }, [rf]);
  const screenToFlow = useCallback((point: { x: number; y: number }) => {
    const p = rf.screenToFlowPosition(point);
    return { x: p.x, y: p.y };
  }, [rf]);
  const getViewportRect = useCallback(() => {
    const bounds = hostRef.current?.getBoundingClientRect();
    if (!bounds || !bounds.width || !bounds.height) return null;
    const topLeft = rf.screenToFlowPosition({ x: bounds.left, y: bounds.top });
    const bottomRight = rf.screenToFlowPosition({ x: bounds.right, y: bounds.bottom });
    return { x: topLeft.x, y: topLeft.y, width: bottomRight.x - topLeft.x, height: bottomRight.y - topLeft.y };
  }, [rf, hostRef]);

  // The camera when the canvas opens, and after the path or the workflow
  // changes: a workflow left at its root level and opened again gets the
  // camera the user left it at; a level visited before gets its cached
  // camera; otherwise a level with nodes is framed once they are measured,
  // and an empty one (a new tab) opens at 100 % at the origin. A frame asked
  // for this workflow by whoever opened it (an import) wins over a saved
  // camera.
  const lastNavRef = useRef<{ key: string; workflowId: string | null; path: string[] } | null>(null);
  const savedViewportRef = useRef(savedViewport); savedViewportRef.current = savedViewport;
  const onLeaveWorkflowRef = useRef(onLeaveWorkflow); onLeaveWorkflowRef.current = onLeaveWorkflow;
  useEffect(() => {
    const id = workflowId ?? null;
    const key = `${id ?? ''}::${path.join('.')}`;
    const last = lastNavRef.current;
    if (last?.key === key) return;
    lastNavRef.current = { key, workflowId: id, path };
    const leftWorkflow = last !== null && last.workflowId !== id;
    if (leftWorkflow && last.workflowId && last.path.length === 0) {
      const { x, y, zoom } = rf.getViewport();
      onLeaveWorkflowRef.current?.(last.workflowId, { x, y, scale: zoom });
    }
    if (frameRequestRef.current?.workflowId === id && frameRequestRef.current.staleNodes) return;
    const saved = leftWorkflow && id && path.length === 0 ? savedViewportRef.current?.(id) : null;
    const cached = last === null ? null : readCachedViewport(id, path);
    const camera: Viewport | null = saved ? { x: saved.x, y: saved.y, zoom: saved.scale } : cached;
    if (camera) {
      frameRequestRef.current = null;
      void rf.setViewport(camera);
    } else if (shouldFitOnOpen(refs.nodes.current.length)) {
      requestFrame({ workflowId: id, staleNodes: null });
    } else if (last !== null) {
      frameRequestRef.current = null;
      void rf.setViewport(DEFAULT_VIEWPORT);
    }
  }, [path, workflowId, rf, refs, requestFrame]);

  return {
    fitView, frameWorkflow, focusNode, zoomToActualSize, setViewport, getViewport, screenToFlow, getViewportRect,
    dropFrameOnUserMove, frameAspect, revealBox,
  };
}
