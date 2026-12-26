// The workflow canvas, on native React Flow (@xyflow/react): React Flow does
// pan and zoom, dragging, selection, linking, the controls, the minimap and the
// background. This file composes the hooks that connect it to the workflow
// (hooks/: settings, the subgraph level on screen, the reconciled React Flow
// graph, links, edits, camera, placement and Quick Add, context menus),
// exposes the imperative handle, hands the level on screen to the inspector
// and draws the canvas chrome, the one selection toolbar among it.
import { useCallback, useRef, useState, forwardRef, memo, useImperativeHandle, lazy, Suspense } from 'react';
import {
  ReactFlow, ReactFlowProvider, Background, BackgroundVariant, MiniMap, SelectionMode,
  useKeyPress, useReactFlow, type Node as RFNode,
} from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import { useAtomValue, useSetAtom } from 'jotai';
import { useTranslation } from 'react-i18next';
import type { WorkflowNode, WorkflowEdge, ObjectInfo } from '../../types';
import type { Comment } from '../../collab/types';
import { setSetting } from '../../settings/store';
import { logError } from '../../state/logging';
import { nodeLogsTargetAtom } from '../../features/runFeedback/runResults';
import { useNodeSelectionRequest } from '../../features/canvasInput/createNode';
import { usePublishCanvasLevel } from '../../features/inspector/inspectorState';
import { DEFAULT_VIEWPORT, MIN_ZOOM } from '../../utils/cameraPolicy';
import { notifyCodeLoadFailure } from '../../utils/codeLoadNotice';
import { isIOPanelNodeId, viewPrefix } from '../../utils/subgraphView';
import type { CanvasHistoryCallbacks, GraphNode, WorkflowCanvasRef } from './canvasModel';
import { buildMenuItems } from './canvasMenus';
import CanvasControls from './CanvasControls';
import BioNode from './BioNode';
import BioEdge from './BioEdge';
import GroupNode from './GroupNode';
import SubgraphIONode from './SubgraphIONode';
import SubgraphBreadcrumb from './SubgraphBreadcrumb';
import CollabCursors from './CollabCursors';
import SelectionToolbar from './SelectionToolbar';
import ContextMenu from '../ui/ContextMenu';
import ErrorBoundary, { LazySurface } from '../layout/ErrorBoundary';
import HelperLines from './HelperLines';
import QuickAdd from './QuickAdd';
import PendingLink from './PendingLink';
import ConnectionFeedback from './ConnectionFeedback';
import CanvasTooltip from './CanvasTooltip';
import ZoomLod from './ZoomLod';
import { BioNodeActionsContext } from './bioNodeActions';
import { useCanvasSettings } from './hooks/useCanvasSettings';
import { useSubgraphView } from './hooks/useSubgraphView';
import { useRfGraph } from './hooks/useRfGraph';
import { useConnections } from './hooks/useConnections';
import { useCanvasActions } from './hooks/useCanvasActions';
import { useCanvasCamera } from './hooks/useCanvasCamera';
import { useCanvasResize } from './hooks/useCanvasResize';
import { useCanvasOverlays } from './hooks/useCanvasOverlays';
import { useCanvasMenu } from './hooks/useCanvasMenu';
import { useCanvasPlacement } from './hooks/useCanvasPlacement';
import { endOutsideTextSelection, useCanvasSelection, useCursorBroadcast } from './hooks/useCanvasPresence';
import { useFieldFocusGuard } from './hooks/useFieldFocusGuard';

export type { WorkflowCanvasRef };

// Loaded when the Debug overlay setting is first switched on.
const Devtools = lazy(() => import('./Devtools'));
// Loaded with the first look at a node's log.
const AnchoredNodeLogsPopover = lazy(() => import('./NodeLogsPopover').then(module => ({ default: module.AnchoredNodeLogsPopover })));
// Loaded with the first comment. Without it the canvas goes on, and the person is told.
const NodeComments = lazy(() => import('./NodeComments').catch((error: unknown) => {
  if (!notifyCodeLoadFailure(error)) throw error;
  return { default: () => null };
}));

const NODE_TYPES = { bio: BioNode, group: GroupNode, subgraphIO: SubgraphIONode };
const EDGE_TYPES = { bio: BioEdge };

// Stable prop references — React Flow re-processes when array/object/function
// props change identity, so any that don't depend on state live at module scope
// (React Flow performance guidance). Delete and Backspace are the bindings of
// the Delete command, not React Flow's own keys.
const MULTISELECT_KEYS = ['Shift', 'Meta', 'Control'];
const PAN_ON_DRAG = [1, 2];
const PRO_OPTIONS = { hideAttribution: true };
const DEFAULT_EDGE_OPTIONS = { type: 'bio' };
// Above this many nodes at the current level React Flow mounts only the nodes
// in view: a large graph pans at full frame rate, a small one never pays the
// mount churn of nodes entering and leaving the viewport.
const CULL_NODE_THRESHOLD = 80;
const EMPTY_COMMENTS: Comment[] = [];
const MINIMAP_NODE_COLOR = (n: RFNode) => {
  const d = n.data as { g?: { color?: string }; color?: string } | undefined;
  return d?.g?.color ?? d?.color ?? '#64748b';
};
const hideComments = () => setSetting('bionodulo.canvas.showComments', false);

interface WorkflowCanvasProps extends CanvasHistoryCallbacks {
  nodes: WorkflowNode[];
  edges: WorkflowEdge[];
  objectInfo: ObjectInfo;
  /** Active workflow (tab) id + display name — own the subgraph nav stack and
   *  the breadcrumb's root crumb. */
  workflowId?: string;
  workflowName?: string;
  onNodesChange: (nodes: WorkflowNode[]) => void;
  onEdgesChange: (edges: WorkflowEdge[]) => void;
  snapToGrid: boolean;
  showMinimap: boolean;
  missingDependencyNodeIds?: Set<string>;
  onExecuteSelected?: (nodeIds: string[]) => void;
  // --- Collaboration (multiplayer + comments) ---
  collabSessionActive?: boolean;
  currentUserId?: string;
  currentUserName?: string;
  currentUserColor?: string;
  nodeComments?: Comment[];
  onAddComment?: (content: string, nodeId: string | null, parentId: string | null) => void;
  onResolveComment?: (id: string) => void;
  onDeleteComment?: (id: string) => void;
  /** Where the user left a workflow's root level last time, applied when the canvas switches to it. */
  savedViewport?: (workflowId: string) => { x: number; y: number; scale: number } | null;
  /** The canvas leaves a workflow's root level for another workflow: this is where the user left it. */
  onLeaveWorkflow?: (workflowId: string, viewport: { x: number; y: number; scale: number }) => void;
  /** The view of a workflow's root level came to rest (a pan, a zoom, a fit): where the tab is now. */
  onViewportChange?: (workflowId: string, viewport: { x: number; y: number; scale: number }) => void;
}

const WorkflowCanvasInner = forwardRef<WorkflowCanvasRef, WorkflowCanvasProps>(function WorkflowCanvasInner({
  nodes, edges, objectInfo, workflowId, workflowName, onNodesChange, onEdgesChange, onPushHistory,
  snapToGrid, showMinimap, missingDependencyNodeIds, onExecuteSelected,
  collabSessionActive = false, currentUserId = '', currentUserName = '', currentUserColor = '#6366f1',
  nodeComments, onAddComment, onResolveComment, onDeleteComment,
  savedViewport, onLeaveWorkflow, onViewportChange, onBeginHistory = onPushHistory, onEndHistory = onPushHistory,
}, ref) {
  const { t } = useTranslation();
  const rf = useReactFlow();
  const settings = useCanvasSettings();
  const locked = settings.viewportLocked;
  const hostRef = useRef<HTMLDivElement>(null);
  // While Space (React Flow's pan key) is held the graph ignores the pointer
  // (see .is-space-panning), so a drag that starts on a node pans as well.
  const spaceHeld = useKeyPress('Space', { preventDefault: false }) && !locked;

  const view = useSubgraphView({ nodes, edges, workflowId, objectInfo, onNodesChange, onEdgesChange, onPushHistory });
  const { refs, jumpToNavDepth } = view;
  const { selectedIds, selectedIdsRef, selectedLinkIdsRef, onSelectionChange } = useCanvasSelection();
  const cursor = useCursorBroadcast();
  const graph = useRfGraph({ view, objectInfo, settings, missingDependencyNodeIds, snapToGrid, workflowId, onPushHistory });
  const camera = useCanvasCamera({
    hostRef, view, rfNodesRef: graph.nodesRef, setRfNodes: graph.setNodes, workflowId, savedViewport, onLeaveWorkflow, locked,
  });
  // The canvas starts where its tab was left, also after a reload: React Flow
  // sets up its pan and zoom at this camera, so no later move is needed.
  const [startViewport] = useState(() => {
    const saved = workflowId ? savedViewport?.(workflowId) : null;
    return saved ? { x: saved.x, y: saved.y, zoom: saved.scale } : DEFAULT_VIEWPORT;
  });
  const { fitView, frameWorkflow, focusNode, zoomToActualSize, setViewport, getViewport, screenToFlow, getViewportRect } = camera;
  useCanvasResize({ hostRef, locked, framePending: camera.framePending, measuredBoxes: camera.measuredBoxes, selectedIds: selectedIdsRef });
  useFieldFocusGuard({ hostRef, locked });
  const connections = useConnections({
    view, objectInfo, outTypeByNodeOutput: graph.outTypeByNodeOutput, inTypeByNodeInput: graph.inTypeByNodeInput,
    screenToFlow, onPushHistory,
  });
  useNodeSelectionRequest(graph.nodes, graph.setNodes);
  const placement = useCanvasPlacement({
    hostRef, view, workflowId, objectInfo, snapGrid: snapToGrid ? settings.gridSize : null, screenToFlow,
    dropFrameOnUserMove: camera.dropFrameOnUserMove,
  });

  const { menu, onNodeContextMenu, onEdgeContextMenu, onPaneContextMenu, openFor, close: closeMenu } = useCanvasMenu(graph.setNodes, graph.setEdges);
  usePublishCanvasLevel(view.nodes, view.edges);
  const [commentOpenNodeId, setCommentOpenNodeId] = useState<string | null>(null);
  // Per-node log viewer, opened from the node context menu or a node's "View
  // log". It sits beside the node and follows it.
  const logsNodeId = useAtomValue(nodeLogsTargetAtom);
  const setLogsNodeId = useSetAtom(nodeLogsTargetAtom);
  const closeLogs = useCallback(() => setLogsNodeId(null), [setLogsNodeId]);

  const edits = useCanvasActions({
    view, hostRef, setRfNodes: graph.setNodes, selectedIdsRef, onExecuteSelected, onPushHistory, onBeginHistory, onEndHistory,
    onNodesChange, onEdgesChange, fitView, revealBox: camera.revealBox, frameAspect: camera.frameAspect, pastePoint: placement.pastePoint, menuOpen: menu !== null,
    openComments: setCommentOpenNodeId, objectInfo,
  });
  const { actions, executeSelected, createGroupFromSelection, ungroupSelection, autoLayout, exitSubgraph } = edits;
  // Route React Flow's internal warnings/errors into the app log instead of the
  // bare console (e.g. missing-styles or invalid-parent warnings).
  const onError = useCallback((code: string, message: string) => {
    logError('reactflow', new Error(`[${code}] ${message}`));
  }, []);
  const prefix = viewPrefix(view.path);
  const toolbarIds = selectedIds.filter(id => !isIOPanelNodeId(id, prefix));
  useCanvasOverlays({ hostRef, selectedIds });
  // A subgraph level keeps a camera of its own; the tab's is its root level's.
  const onMoveEnd = useCallback((_: unknown, { x, y, zoom }: { x: number; y: number; zoom: number }) => {
    if (workflowId && view.path.length === 0) onViewportChange?.(workflowId, { x, y, scale: zoom });
  }, [workflowId, view.path.length, onViewportChange]);

  // The imperative handle is how the rest of the editor acts on the canvas.
  // focusNode selects and frames a node; screenToFlow and getViewportRect place
  // what is created from outside the canvas at the pointer or in view; the
  // commands run `actions` with the nodes or the target they act on.
  useImperativeHandle(ref, () => ({
    fitView, frameWorkflow, focusNode, zoomToActualSize, setViewport, getViewport, screenToFlow, getViewportRect,
    getSelectedNodeIds: () => Array.from(selectedIdsRef.current),
    getSelectedLinkIds: () => Array.from(selectedLinkIdsRef.current),
    getSelectedFrameIds: () => refs.nodes.current
      .filter(node => node.type === 'group' && selectedIdsRef.current.has(node.id)).map(node => node.id),
    executeSelected, createGroupFromSelection, ungroupSelection, exitSubgraph, autoLayout, actions,
  }), [
    fitView, frameWorkflow, focusNode, zoomToActualSize, setViewport, getViewport, screenToFlow, getViewportRect, selectedIdsRef, selectedLinkIdsRef, refs,
    executeSelected, createGroupFromSelection, ungroupSelection, exitSubgraph, autoLayout, actions,
  ]);

  const menuTarget = menu?.target;
  const menuNode = menuTarget && 'nodeId' in menuTarget ? refs.nodes.current.find(n => n.id === menuTarget.nodeId) : undefined;

  return (
    <BioNodeActionsContext.Provider value={actions}>
      <div
        ref={hostRef}
        className={`workflow-canvas-host ${settings.nodeShadow ? '' : 'bio-no-node-shadow'}${spaceHeld ? ' is-space-panning' : ''}${settings.linksHidden ? ' links-hidden' : ''}`}
        style={settings.hostStyle}
        onMouseMove={event => { placement.trackPointer(event); if (collabSessionActive) cursor.onMouseMove(event); }}
        onMouseLeave={() => { placement.forgetPointer(); if (collabSessionActive) cursor.onMouseLeave(); }}
        onDoubleClick={placement.onHostDoubleClick}
        onPointerDownCapture={endOutsideTextSelection}
      >
      <ReactFlow
        nodes={graph.nodes}
        edges={graph.edges}
        nodeTypes={NODE_TYPES}
        edgeTypes={EDGE_TYPES}
        onNodesChange={graph.onNodesChange}
        onEdgesChange={graph.onEdgesChange}
        onNodeDragStart={graph.onNodeDragStart}
        onNodeDragStop={graph.onNodeDragStop}
        onConnect={connections.onConnect}
        onConnectEnd={connections.onConnectEnd}
        edgesReconnectable={settings.edgeReconnectable}
        onReconnectStart={settings.edgeReconnectable ? connections.onReconnectStart : undefined}
        onReconnect={settings.edgeReconnectable ? connections.onReconnect : undefined}
        onReconnectEnd={settings.edgeReconnectable ? connections.onReconnectEnd : undefined}
        isValidConnection={connections.isValidConnection}
        onDelete={edits.onDelete}
        onBeforeDelete={edits.onBeforeDelete}
        onSelectionChange={onSelectionChange}
        onNodeContextMenu={onNodeContextMenu}
        onNodeDoubleClick={edits.onNodeDoubleClick}
        onPaneContextMenu={onPaneContextMenu}
        onEdgeContextMenu={onEdgeContextMenu}
        onError={onError}
        defaultEdgeOptions={DEFAULT_EDGE_OPTIONS}
        snapToGrid={snapToGrid}
        snapGrid={settings.snapGrid}
        deleteKeyCode={null}
        multiSelectionKeyCode={MULTISELECT_KEYS}
        connectionLineType={settings.connectionLineType}
        connectionRadius={settings.connectionRadius}
        elevateEdgesOnSelect
        elevateNodesOnSelect
        selectionOnDrag
        selectionMode={SelectionMode.Partial}
        panOnDrag={locked ? false : PAN_ON_DRAG}
        panActivationKeyCode={locked ? null : 'Space'}
        panOnScroll={!locked && settings.panOnScroll}
        zoomOnScroll={!locked && !settings.panOnScroll}
        zoomOnPinch={!locked}
        autoPanOnNodeDrag={!locked}
        autoPanOnConnect={!locked}
        autoPanOnSelection={!locked}
        autoPanOnNodeFocus={!locked}
        zoomOnDoubleClick={false}
        onlyRenderVisibleElements={view.nodes.length > CULL_NODE_THRESHOLD}
        onMoveStart={placement.onMoveStart}
        onMoveEnd={onMoveEnd}
        defaultViewport={startViewport}
        minZoom={MIN_ZOOM}
        maxZoom={4}
        colorMode={settings.colorMode}
        proOptions={PRO_OPTIONS}
      >
        {settings.background !== null && (
          <Background
            variant={settings.background}
            gap={settings.background === BackgroundVariant.Dots ? settings.gridSize : settings.gridSize * 2}
            size={1}
          />
        )}
        {settings.showControls && <CanvasControls onFit={fitView} onArrange={autoLayout} locked={locked} />}
        {/* A map of nothing is an empty white box: it waits for the first node. */}
        {showMinimap && view.nodes.length > 0 && <MiniMap className="bio-minimap" pannable={!locked} zoomable={!locked} nodeColor={MINIMAP_NODE_COLOR} />}
        <SelectionToolbar selectedIds={toolbarIds} dragging={graph.dragging} onColor={actions.setColor} onMore={openFor} />
        {(graph.helperLines.horizontal !== undefined || graph.helperLines.vertical !== undefined) && (
          <HelperLines horizontal={graph.helperLines.horizontal} vertical={graph.helperLines.vertical} />
        )}
        {/* Multiplayer: remote cursors and comment pins are drawn in flow coords via
            <ViewportPortal> so they pan and zoom with the graph; the comment thread
            popover is placed on the screen beside its node (NodeComments). */}
        {collabSessionActive && (
          <CollabCursors currentUserId={currentUserId} />
        )}
        {settings.showComments && onAddComment && onResolveComment && onDeleteComment && Boolean(nodeComments?.length || commentOpenNodeId) && (
          <Suspense fallback={null}>
            <NodeComments
              comments={nodeComments ?? EMPTY_COMMENTS} nodes={nodes} path={view.path}
              currentUserId={currentUserId} currentUserName={currentUserName} currentUserColor={currentUserColor}
              openNodeId={commentOpenNodeId} onOpenChange={setCommentOpenNodeId} onEnterSubgraph={actions.enterSubgraph}
              onAddComment={onAddComment} onResolveComment={onResolveComment} onDeleteComment={onDeleteComment} onHideComments={hideComments}
            />
          </Suspense>
        )}
        {settings.showDebugOverlay && <ErrorBoundary name="Devtools" variant="inline"><Suspense fallback={null}><Devtools /></Suspense></ErrorBoundary>}
        <PendingLink />
        <ConnectionFeedback hostRef={hostRef} explain={connections.explain} linksHidden={settings.linksHidden} />
        <CanvasTooltip hostRef={hostRef} />
        <ZoomLod hostRef={hostRef} />
      </ReactFlow>
      <QuickAdd objectInfo={objectInfo} hostRef={hostRef} onAdd={edits.addFromQuickAdd} />
      {/* Subgraph drill-down breadcrumb — only visible inside a subgraph. */}
      <SubgraphBreadcrumb
        rootTitle={workflowName || t('canvas.subgraphWorkflowFallbackName')}
        stack={view.stack.slice(0, view.path.length)}
        onJump={jumpToNavDepth}
      />
      {menu && (
        <ContextMenu x={menu.x} y={menu.y} onClose={closeMenu} items={buildMenuItems(menu.target, {
          node: menuNode, selectionSize: selectedIdsRef.current.size, canComment: Boolean(onAddComment), t,
        })} />
      )}
      {logsNodeId && (
        <LazySurface name={t('canvas.nodeLogs.title')} onClose={closeLogs}>
          <AnchoredNodeLogsPopover nodeId={logsNodeId} onClose={closeLogs}
            title={
              (rf.getNode(logsNodeId)?.data as { g?: GraphNode } | undefined)?.g?.title
              ?? refs.nodes.current.find(n => n.id === logsNodeId)?.type
            }
          />
        </LazySurface>
      )}
      </div>
    </BioNodeActionsContext.Provider>
  );
});

function WorkflowCanvas(props: WorkflowCanvasProps, ref: React.Ref<WorkflowCanvasRef>) {
  return (
    <ReactFlowProvider>
      <WorkflowCanvasInner {...props} ref={ref} />
    </ReactFlowProvider>
  );
}

// Drawn again when its props change: the open workflow, the catalogue or a handler.
export default memo(forwardRef<WorkflowCanvasRef, WorkflowCanvasProps>(WorkflowCanvas));
