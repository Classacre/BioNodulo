// The workflow canvas, on native React Flow (@xyflow/react): React Flow does
// pan and zoom, dragging, selection, linking, deleting, the controls, the
// minimap and the background. This file composes the hooks that connect it to
// the workflow, exposes the imperative handle and draws the canvas chrome:
//   hooks/useCanvasSettings  the canvas settings
//   hooks/useSubgraphView    the level on screen (the root or a subgraph) and its write-back
//   hooks/useRfGraph         React Flow nodes and edges reconciled from the workflow
//   hooks/useConnections     making and checking links
//   hooks/useCanvasActions   edits from the toolbars and menus, grouping, deletes
//   hooks/useCanvasCamera    fits, framing, focus and screen-to-flow conversion
//   hooks/useCanvasMenu      which context menu is open; canvasMenus builds its items from command ids
//   QuickAdd, PendingLink    the node search opened at the pointer, and the link it was opened from
import { useCallback, useEffect, useLayoutEffect, useRef, useState, forwardRef, useImperativeHandle, lazy, Suspense } from 'react';
import {
  ReactFlow, ReactFlowProvider, Background, BackgroundVariant, MiniMap, NodeToolbar, Position, SelectionMode,
  useKeyPress, useReactFlow, type Node as RFNode,
} from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import { useAtomValue, useSetAtom } from 'jotai';
import { useTranslation } from 'react-i18next';
import type { WorkflowNode, WorkflowEdge, ObjectInfo } from '../../types';
import type { AwarenessState, Comment } from '../../collab/types';
import { setSetting } from '../../settings/store';
import { useCommand } from '../../commands/useCommand';
import { logError } from '../../state/logging';
import { setCanvasPlacementReader } from '../../state/canvasViewport';
import { canvasChromeAtom } from '../../state/layoutAtoms';
import { nodeLogsTargetAtom } from '../../features/runFeedback/runResults';
import { useNodeSelectionRequest } from '../../features/canvasInput/createNode';
import { createCanvasPlacementReader } from '../../features/canvasInput/placement';
import { closeQuickAdd, isEmptyCanvasTarget, openQuickAdd } from '../../features/canvasInput/quickAdd';
import { DEFAULT_VIEWPORT } from '../../utils/cameraPolicy';
import type { GraphNode, WorkflowCanvasRef } from './canvasModel';
import { buildMenuItems } from './canvasMenus';
import CanvasControls from './CanvasControls';
import BioNode from './BioNode';
import BioEdge from './BioEdge';
import GroupNode from './GroupNode';
import SubgraphIONode from './SubgraphIONode';
import SubgraphBreadcrumb from './SubgraphBreadcrumb';
import CollabCursors from './CollabCursors';
import NodeComments from './NodeComments';
import ContextMenu from '../ui/ContextMenu';
import ErrorBoundary, { LazySurface } from '../layout/ErrorBoundary';
import { AnchoredNodeLogsPopover } from './NodeLogsPopover';
import HelperLines from './HelperLines';
import QuickAdd from './QuickAdd';
import PendingLink from './PendingLink';
import { BioNodeActionsContext, MultiSelectContext } from './bioNodeActions';
import { useCanvasSettings } from './hooks/useCanvasSettings';
import { useSubgraphView } from './hooks/useSubgraphView';
import { useRfGraph } from './hooks/useRfGraph';
import { useConnections } from './hooks/useConnections';
import { useCanvasActions } from './hooks/useCanvasActions';
import { useCanvasCamera } from './hooks/useCanvasCamera';
import { useCanvasMenu } from './hooks/useCanvasMenu';
import { useCanvasSelection, useCursorBroadcast } from './hooks/useCanvasPresence';

export type { WorkflowCanvasRef };

// Loaded when a node's properties are first opened.
const NodePropertiesDialog = lazy(() => import('./NodePropertiesDialog'));
// Loaded when the Debug overlay setting is first switched on.
const Devtools = lazy(() => import('./Devtools'));

const NODE_TYPES = { bio: BioNode, group: GroupNode, subgraphIO: SubgraphIONode };
const EDGE_TYPES = { bio: BioEdge };

// Stable prop references — React Flow re-processes when array/object/function
// props change identity, so any that don't depend on state live at module scope
// (React Flow performance guidance).
const DELETE_KEYS = ['Backspace', 'Delete'];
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

interface WorkflowCanvasProps {
  nodes: WorkflowNode[];
  edges: WorkflowEdge[];
  objectInfo: ObjectInfo;
  /** Active workflow (tab) id + display name — own the subgraph nav stack and
   *  the breadcrumb's root crumb. */
  workflowId?: string;
  workflowName?: string;
  onNodesChange: (nodes: WorkflowNode[]) => void;
  onEdgesChange: (edges: WorkflowEdge[]) => void;
  onPushHistory: () => void;
  snapToGrid: boolean;
  showMinimap: boolean;
  missingDependencyNodeIds?: Set<string>;
  onExecuteSelected?: (nodeIds: string[]) => void;
  // --- Collaboration (multiplayer + comments) ---
  collabSessionActive?: boolean;
  collabUsers?: AwarenessState[];
  currentUserId?: string;
  currentUserName?: string;
  currentUserColor?: string;
  /** Publish this client's cursor (world coords) to awareness. */
  onCollabCursor?: (cursor: AwarenessState['cursor']) => void;
  /** Publish this client's node selection to awareness. */
  onCollabSelection?: (selection: AwarenessState['selection']) => void;
  nodeComments?: Comment[];
  onAddComment?: (content: string, nodeId: string | null, parentId: string | null) => void;
  onResolveComment?: (id: string) => void;
  onDeleteComment?: (id: string) => void;
  /** Where the user left a workflow's root level last time, applied when the canvas switches to it. */
  savedViewport?: (workflowId: string) => { x: number; y: number; scale: number } | null;
  /** The canvas leaves a workflow's root level for another workflow: this is where the user left it. */
  onLeaveWorkflow?: (workflowId: string, viewport: { x: number; y: number; scale: number }) => void;
}

const WorkflowCanvasInner = forwardRef<WorkflowCanvasRef, WorkflowCanvasProps>(function WorkflowCanvasInner({
  nodes, edges, objectInfo, workflowId, workflowName, onNodesChange, onEdgesChange, onPushHistory,
  snapToGrid, showMinimap, missingDependencyNodeIds, onExecuteSelected,
  collabSessionActive = false, collabUsers, currentUserId = '', currentUserName = '', currentUserColor = '#6366f1',
  onCollabCursor, onCollabSelection, nodeComments, onAddComment, onResolveComment, onDeleteComment,
  savedViewport, onLeaveWorkflow,
}, ref) {
  const { t } = useTranslation();
  const rf = useReactFlow();
  // Running part of a workflow needs a local host, so the node toolbars offer
  // it exactly where the command for it exists.
  const runSelected = useCommand('workflow.runSelected');
  const canRunNodes = runSelected.visible;
  const settings = useCanvasSettings();
  const hostRef = useRef<HTMLDivElement>(null);
  // The bottom console keeps the zoom controls and the minimap in view above
  // it; it measures the ones registered here, as they come and go.
  const setCanvasChrome = useSetAtom(canvasChromeAtom);
  useLayoutEffect(() => {
    const host = hostRef.current;
    setCanvasChrome(host ? Array.from(host.querySelectorAll<HTMLElement>('.react-flow__controls, .react-flow__minimap')) : []);
  }, [setCanvasChrome, settings.showControls, showMinimap]);
  useLayoutEffect(() => () => setCanvasChrome([]), [setCanvasChrome]);
  // Space is React Flow's pan key, but a drag that starts on a node or an edge
  // still moves or selects it. While Space is held the graph ignores the
  // pointer (see .is-space-panning), so the drag reaches the pane and pans from
  // anywhere. React Flow's own listener already keeps Space out of text fields
  // and stops it from scrolling the page.
  const spaceHeld = useKeyPress('Space', { preventDefault: false });

  const view = useSubgraphView({ nodes, edges, workflowId, onNodesChange, onEdgesChange, onPushHistory });
  const { refs, jumpToNavDepth, enterSubgraphNode } = view;
  const { selectedIds, selectedIdsRef, onSelectionChange } = useCanvasSelection(onCollabSelection);
  const cursor = useCursorBroadcast(onCollabCursor);
  const graph = useRfGraph({ view, objectInfo, settings, missingDependencyNodeIds, snapToGrid, workflowId, onPushHistory });
  const camera = useCanvasCamera({
    hostRef, view, rfNodesRef: graph.nodesRef, setRfNodes: graph.setNodes, workflowId, savedViewport, onLeaveWorkflow,
  });
  const { fitView, frameWorkflow, focusNode, setViewport, getViewport, screenToFlow, getViewportRect } = camera;
  const connections = useConnections({
    view, objectInfo, outTypeByNodeOutput: graph.outTypeByNodeOutput, inTypeByNodeInput: graph.inTypeByNodeInput,
    screenToFlow, onPushHistory,
  });
  useNodeSelectionRequest(graph.nodes, graph.setNodes);

  // Where nodes added from outside the canvas can go: what is in view, what
  // is taken, and the grid they snap to.
  const objectInfoRef = useRef(objectInfo); objectInfoRef.current = objectInfo;
  const snapGridRef = useRef<number | null>(null); snapGridRef.current = snapToGrid ? settings.gridSize : null;
  useEffect(() => {
    setCanvasPlacementReader(createCanvasPlacementReader({
      host: () => hostRef.current,
      screenToFlow: point => rf.screenToFlowPosition(point),
      nodes: () => view.refs.nodes.current,
      objectInfo: () => objectInfoRef.current,
      measured: id => {
        const size = rf.getNode(id)?.measured;
        return size?.width && size.height ? { width: size.width, height: size.height } : undefined;
      },
      snapGrid: () => snapGridRef.current,
    }));
    return () => setCanvasPlacementReader(null);
  }, [rf, view.refs]);

  // Quick Add belongs to the level it was opened on: it closes when the tab or
  // the level changes, and when the user starts to pan or zoom.
  const levelKey = `${workflowId ?? ''}::${view.path.join('.')}`;
  useEffect(() => () => closeQuickAdd(), [levelKey]);
  const { dropFrameOnUserMove } = camera;
  const onMoveStart = useCallback((event: MouseEvent | TouchEvent | null) => {
    dropFrameOnUserMove(event);
    closeQuickAdd();
  }, [dropFrameOnUserMove]);
  // A double-click on empty canvas (or inside a group frame) opens Quick Add
  // there; React Flow's zoom on double-click is off, as one gesture cannot mean both.
  const onHostDoubleClick = useCallback((event: React.MouseEvent) => {
    if (!isEmptyCanvasTarget(event.target)) return;
    const screen = { x: event.clientX, y: event.clientY };
    openQuickAdd({ screen, flow: screenToFlow(screen) });
  }, [screenToFlow]);

  const { menu, onNodeContextMenu, onEdgeContextMenu, onPaneContextMenu, close: closeMenu } = useCanvasMenu();
  const [propsNodeId, setPropsNodeId] = useState<string | null>(null);
  const [commentOpenNodeId, setCommentOpenNodeId] = useState<string | null>(null);
  // Per-node log viewer, opened from the node context menu or a node's "View
  // log". It sits beside the node and follows it.
  const logsNodeId = useAtomValue(nodeLogsTargetAtom);
  const setLogsNodeId = useSetAtom(nodeLogsTargetAtom);
  const closeLogs = useCallback(() => setLogsNodeId(null), [setLogsNodeId]);

  const edits = useCanvasActions({
    view, hostRef, setRfNodes: graph.setNodes, selectedIdsRef, canRunNodes, onExecuteSelected, onPushHistory,
    onNodesChange, onEdgesChange, fitView, openProperties: setPropsNodeId, openComments: setCommentOpenNodeId,
  });
  const { actions, executeSelected, createGroupFromSelection, ungroupSelection, autoLayout } = edits;

  // Exits one level (unless a context menu is open — the menu owns Esc).
  const exitSubgraph = useCallback(() => {
    if (menu) return;
    jumpToNavDepth(refs.path.current.length - 1);
  }, [menu, jumpToNavDepth, refs]);
  const onNodeDoubleClick = useCallback((_e: React.MouseEvent, node: RFNode) => {
    enterSubgraphNode(node.id);
  }, [enterSubgraphNode]);
  // Route React Flow's internal warnings/errors into the app log instead of the
  // bare console (e.g. missing-styles or invalid-parent warnings).
  const onError = useCallback((code: string, message: string) => {
    logError('reactflow', new Error(`[${code}] ${message}`));
  }, []);

  // The imperative handle is how the rest of the editor acts on the canvas.
  // focusNode selects and frames a node; screenToFlow and getViewportRect place
  // what is created from outside the canvas at the pointer or in view; the
  // canvas menu commands run `actions` with the target a menu was opened on.
  useImperativeHandle(ref, () => ({
    fitView, frameWorkflow, focusNode, setViewport, getViewport, screenToFlow, getViewportRect,
    getSelectedNodeIds: () => Array.from(selectedIdsRef.current),
    executeSelected, createGroupFromSelection, ungroupSelection, exitSubgraph, autoLayout, actions,
  }), [
    fitView, frameWorkflow, focusNode, setViewport, getViewport, screenToFlow, getViewportRect, selectedIdsRef,
    executeSelected, createGroupFromSelection, ungroupSelection, exitSubgraph, autoLayout, actions,
  ]);

  const menuTarget = menu?.target;
  const menuNode = menuTarget && 'nodeId' in menuTarget ? refs.nodes.current.find(n => n.id === menuTarget.nodeId) : undefined;
  const propsNode = propsNodeId ? refs.nodes.current.find(n => n.id === propsNodeId) ?? null : null;

  return (
    <BioNodeActionsContext.Provider value={actions}>
    <MultiSelectContext.Provider value={selectedIds.length > 1}>
      <div
        ref={hostRef}
        className={`workflow-canvas-host ${settings.nodeShadow ? '' : 'bio-no-node-shadow'}${spaceHeld ? ' is-space-panning' : ''}`}
        style={settings.hostStyle}
        onMouseMove={collabSessionActive ? cursor.onMouseMove : undefined}
        onMouseLeave={collabSessionActive ? cursor.onMouseLeave : undefined}
        onDoubleClick={onHostDoubleClick}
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
        onNodeDoubleClick={onNodeDoubleClick}
        onPaneContextMenu={onPaneContextMenu}
        onEdgeContextMenu={onEdgeContextMenu}
        onError={onError}
        defaultEdgeOptions={DEFAULT_EDGE_OPTIONS}
        snapToGrid={snapToGrid}
        snapGrid={settings.snapGrid}
        deleteKeyCode={DELETE_KEYS}
        multiSelectionKeyCode={MULTISELECT_KEYS}
        connectionLineType={settings.connectionLineType}
        connectionRadius={settings.connectionRadius}
        elevateEdgesOnSelect
        elevateNodesOnSelect
        selectionOnDrag
        selectionMode={SelectionMode.Partial}
        panOnDrag={PAN_ON_DRAG}
        panActivationKeyCode="Space"
        panOnScroll={settings.panOnScroll}
        zoomOnScroll={!settings.panOnScroll}
        zoomOnDoubleClick={false}
        onlyRenderVisibleElements={view.nodes.length > CULL_NODE_THRESHOLD}
        onMoveStart={onMoveStart}
        defaultViewport={DEFAULT_VIEWPORT}
        minZoom={0.1}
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
        {settings.showControls && <CanvasControls onFit={fitView} onArrange={autoLayout} />}
        {showMinimap && <MiniMap className="bio-minimap" pannable zoomable nodeColor={MINIMAP_NODE_COLOR} />}
        {/* Multi-select toolbar: React Flow positions a <NodeToolbar> bound to
            several node ids above the selection's bounding box. */}
        <NodeToolbar nodeId={selectedIds} isVisible={selectedIds.length > 1} position={Position.Top} className="bio-node-toolbar">
          <button type="button" title={t('canvas.group.create')} aria-label={t('canvas.group.create')} onClick={createGroupFromSelection}><span aria-hidden>▣</span></button>
          <button type="button" title={t('canvas.subgraphConvertSelection')} aria-label={t('canvas.subgraphConvertSelection')} onClick={actions.convertSelectionToSubgraph}><span aria-hidden>⧠</span></button>
          {canRunNodes && (
            <button type="button" title={t('canvas.menu.run')} aria-label={t('canvas.menu.run')} onClick={executeSelected} disabled={!runSelected.enabled}><span aria-hidden>▶</span></button>
          )}
          <button type="button" className="danger" title={t('canvas.menu.delete')} aria-label={t('canvas.menu.delete')} onClick={edits.deleteSelected}><span aria-hidden>✕</span></button>
        </NodeToolbar>
        {(graph.helperLines.horizontal !== undefined || graph.helperLines.vertical !== undefined) && (
          <HelperLines horizontal={graph.helperLines.horizontal} vertical={graph.helperLines.vertical} />
        )}
        {/* Multiplayer: remote cursors + on-node comment pins/threads, both drawn
            in flow coords via <ViewportPortal> so they pan/zoom with the graph. */}
        {collabSessionActive && collabUsers && (
          <CollabCursors users={collabUsers} currentUserId={currentUserId} />
        )}
        {settings.showComments && onAddComment && onResolveComment && onDeleteComment && (
          <NodeComments
            comments={nodeComments ?? EMPTY_COMMENTS}
            currentUserId={currentUserId}
            currentUserName={currentUserName}
            currentUserColor={currentUserColor}
            openNodeId={commentOpenNodeId}
            onOpenChange={setCommentOpenNodeId}
            onAddComment={onAddComment}
            onResolveComment={onResolveComment}
            onDeleteComment={onDeleteComment}
            onHideComments={hideComments}
          />
        )}
        {settings.showDebugOverlay && <ErrorBoundary name="Devtools" variant="inline"><Suspense fallback={null}><Devtools /></Suspense></ErrorBoundary>}
        <PendingLink />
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
          node: menuNode,
          objectInfo,
          allParamInputs: settings.allParamInputs,
          selectionSize: selectedIdsRef.current.size,
          canComment: Boolean(onAddComment),
          t,
        })} />
      )}
      {logsNodeId && (
        <AnchoredNodeLogsPopover
          nodeId={logsNodeId}
          title={
            (rf.getNode(logsNodeId)?.data as { g?: GraphNode } | undefined)?.g?.title
            ?? refs.nodes.current.find(n => n.id === logsNodeId)?.type
          }
          onClose={closeLogs}
        />
      )}
      {propsNode && (
        <LazySurface name={t('canvas.props.title')} onClose={() => setPropsNodeId(null)}>
        <NodePropertiesDialog
          node={propsNode}
          objectInfo={objectInfo}
          onRename={(id, title) => { view.emitNodes(refs.nodes.current.map(n => n.id === id ? { ...n, ui: { ...n.ui, title } } : n)); onPushHistory(); }}
          onParamChange={(id, key, value) => actions.setParam(id, key, value)}
          onClose={() => setPropsNodeId(null)}
        />
        </LazySurface>
      )}
      </div>
    </MultiSelectContext.Provider>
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

export default forwardRef<WorkflowCanvasRef, WorkflowCanvasProps>(WorkflowCanvas);
