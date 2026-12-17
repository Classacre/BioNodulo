import { DoiUploadOverlay } from './doi/DoiUploadOverlay';
import { useState, useCallback, useEffect, useLayoutEffect, useRef, useMemo } from 'react';
import { getDefaultStore, useAtomValue, useSetAtom } from 'jotai';
import { useTranslation } from 'react-i18next';
import EditorShell from './components/layout/EditorShell';
import ErrorBoundary, { LazySurface } from './components/layout/ErrorBoundary';
import WorkflowCanvas, { type WorkflowCanvasRef } from './components/canvas/WorkflowCanvas';

import { cloudLogStorageKey } from './hooks/cloud/useCloudLogStorage';

import type { SampleSheetRun } from './components/modals/BatchSampleSheetModal';
import { promptDialog, toast } from './components/ui';
import { setCommandContext, type CommandDialog, type CommandServices } from './commands/context';
import { installAppCommands } from './commands/definitions';
import { getSetting, setSetting, useSetting, useSettingsReady } from './settings/store';
import { isDesktopApp, offerUpdateOnStartup } from './utils/appUpdate';
import { useObjectInfo } from './hooks/data';
import { useRegistryNodeHydration } from './hooks/data/useRegistryNodeHydration';
import { useQueueMode, useWorkflow, useWorkflowMessages } from './hooks/workflow';
import type { CheckpointRecord } from './hooks/workflow/useWorkflowRuntimeArtifacts';
import { useOwnedWorkflowHistory, useOwnershipEpoch } from './hooks/workflow/useOwnedWorkflowHistory';
import { useInsertWorkflowSnippet } from './hooks/workflow/useInsertWorkflowSnippet';
import { saveWorkflowSnippet } from './state/workflowSnippets';
import { useDeepLinkJoin } from './hooks/collab/useDeepLinkJoin';
import { useCloudConfig, useClerkAuth } from './hooks/cloud';
import { usePaletteTheme } from './hooks/usePaletteTheme';
import { logError } from './state/logging';
import { bootProgress, bootDone } from './state/bootLoader';
import { getRecentWorkflows } from './state/recentWorkflows';
import { getClosedTabs } from './features/workflow/closedTabs';
import type { TabCloseHost } from './features/workflow/closeTabs';
import { SAVED, type TabSaveState } from './features/workflow/saveState';
import { resolveBrowserStorageScope } from './utils/browserStorageScope';
import { duplicateWorkflow } from './utils/duplicateWorkflow';
import { makeConsoleActionCopy } from './utils/consoleActionCopy';
import { isDrawingOnly } from './utils/drawingOnly';
import { createWorkflowId } from './utils/workflowId';
import { useOwnRunStorage } from './features/runs/runOwnership';
import { foreignContent, runContentKey, useQueuePause } from './features/runs/foreignContent';
import { CloudLogPersistence } from './features/runs/CloudLogPersistence';
import {
  createCancelRunHandler,
  createClearHistoryHandler,
  createClearQueueHandler,
  createDeleteHistoryEntryHandler,
  createLoadRunWorkflowHandler,
  createMoveRunHandler,
  createRetryRunHandler,
} from './features/runs/runActions';
import { showRunLog } from './features/runs/runDetail';
import { submitWorkflowRun, type RunSubmissionHost } from './features/runs/runSubmission';
import { issueCountAtom, missingToolNodeIdsAtom, useIssueSources } from './features/issues/issuesStore';
import { locateNode } from './features/issues/locateNode';
import { useRunQueueBootstrap } from './features/runs/useRunQueueBootstrap';
import { useCloudCredits } from './features/cloudRuns/useCloudCredits';
import { useCloudRunMonitor } from './features/cloudRuns/useCloudRunMonitor';
import { createAddNodeFromPalette } from './features/canvasInput/addNodeFromPalette';
import { addNodesToActiveWorkflow, createNodeFromMeta } from './features/canvasInput/createNode';
import { useMediaPaste } from './features/canvasInput/useMediaPaste';
import { canvasDragOver, createWorkspaceFileDrop } from './features/canvasInput/workspaceFileDrop';
import { workflowDocuments } from './features/workflow/documents';
import { createNewWorkflowTab } from './features/workflow/newWorkflowTab';
import { useWorkflowSnapshot } from './features/workflow/useWorkflowSnapshot';
import { useViewportPerTab } from './features/viewport/useViewportPerTab';
import { useDoiFlow } from './features/doi/useDoiFlow';
import { useMcpHostBridge } from './features/mcpHost/useMcpHostBridge';
import {
  toggleAIDrawer,
  openNodeSearch,
  openPanel,
  setRunsDrawerOpen,
  showConsole,
  toggleConsole,
  toggleFocusMode,
  togglePanel,
  toggleRunsDrawer,
} from './features/layout/layoutActions';
import type { PanelHostContext } from './features/panels/panelRegistry';
import { appWebSocketUrl } from './utils/appBase';
import { closeEvents, connectEvents } from './api/events';
import { setLogs } from './state/logs';
import { nodeNamingKey, nodeNamingsOf, nodeTitle } from './utils/runDisplay';
import { canvasRunScopeAtom, getRuns, latestRunAtom, setRuns, updateRun } from './state/runs';
import { runFeedback } from './features/runFeedback/runFeedback';
import { getToken } from './auth/authStorage';
import { isTunnelGuest, useEditorIdentity } from './auth/identity';
import { cloudInviteSessionAtom } from './auth/inviteSession';
import { apiGet, ApiError } from './api/client';
import { safeValidateHostStatus } from './api/validators';
import { authUserAtom } from './state/appAtoms';
import {
  collabRoom, collabRoomIdAtom, useCollabBackendSwitch, useCollabUnit, useCollabWanted,
} from './state/collabSession';
import { focusModeAtom } from './state/layoutAtoms';
import { batchCountAtom, hostStatusAtom, runSubmittingAtom } from './state/runAtoms';
import { openModal } from './features/modals/modalRegistry';
import { useTemplateActions } from './features/templates/useTemplateActions';
import type { Workflow, WorkflowNode, HostStatus } from './types';


type Comment = NonNullable<Workflow['comments']>[number];

function workflowNameSignature(workflows: Workflow[]): string {
  return JSON.stringify(workflows.map(workflow => [workflow.id ?? '', workflow.name || 'Untitled']));
}

export default function App() {
  const { t } = useTranslation();
  const settingsReady = useSettingsReady();
  const {
    workflows, activeIndex, activeWorkflow, dirtyIds, markSaved, tabSaves, saveStateOf, resolveReport,
    setWorkflow, updateWorkflow, editWorkflow, updateWorkflowFromRoom, addTab, addWorkflow, addCloudWorkflow, closeTabs, reopenTabs,
    reorderWorkflows, setActiveIndex, isCloudRow,
    openCloudWorkflow, newCloudWorkflow, saveCloudWorkflowNow, setSharedWorkflow, loadLatest, saveAsCopy,
    cloudSaveStates, retryCloudSave,
    validate, resolve, clearResolveReport, submitRun,
    cloudRestored, cloudLoadError,
  } = useWorkflow();
  // Theme is fully owned by the palette system (usePaletteTheme + state/palettes),
  // which applies the active palette and its light/dark class on load and on change.
  usePaletteTheme();
  const { objectInfo, loading: objectInfoLoading, error: objectInfoError, refresh: refreshObjectInfo, registerNode } = useObjectInfo();
  const { failures: registryRestoreFailures, retry: retryRegistryRestore } = useRegistryNodeHydration(workflows, objectInfo, registerNode);
  useEffect(() => {
    const failedIds = Object.keys(registryRestoreFailures);
    if (failedIds.length === 0) {
      toast.dismiss('registry-node-restore-error');
      return;
    }
    toast.show({
      id: 'registry-node-restore-error', tone: 'error', dismissible: true, duration: 0,
      title: t('registry.restoreErrorTitle'),
      message: t('registry.restoreErrorMessage', {
        count: failedIds.length,
      }),
      actions: [{ label: t('registry.retry'), onClick: retryRegistryRestore, dismiss: true }],
    });
  }, [registryRestoreFailures, retryRegistryRestore, t]);

  // Surface node-registry load failures. An empty/failed registry silently
  // strips node ports and drops every edge (nodes render but nothing connects),
  // so instead of failing quiet we show a persistent, actionable notification.
  // A 401 means the editor session isn't authenticated — prompt sign-in; any
  // other error offers a retry. The registry keeps its last-good value, so an
  // already-loaded canvas stays intact behind the banner.
  const objectInfoErrorShownRef = useRef(false);
  useEffect(() => {
    if (!objectInfoError) {
      objectInfoErrorShownRef.current = false;
      toast.dismiss('object-info-error');
      return;
    }
    if (objectInfoErrorShownRef.current) return;
    objectInfoErrorShownRef.current = true;
    const status = objectInfoError instanceof ApiError ? objectInfoError.status : 0;
    const isAuth = status === 401 || status === 403;
    toast.show({
      id: 'object-info-error',
      tone: 'error',
      dismissible: true,
      duration: 0,
      title: isAuth ? t('objectInfo.authErrorTitle') : t('objectInfo.loadErrorTitle'),
      message: isAuth ? t('objectInfo.authErrorMessage') : t('objectInfo.loadErrorMessage'),
      actions: [
        {
          label: t('objectInfo.retry'),
          onClick: () => { objectInfoErrorShownRef.current = false; void refreshObjectInfo(); },
          dismiss: true,
        },
      ],
    });
  }, [objectInfoError, refreshObjectInfo, t]);

  // Drive the inline boot loader (index.html) as the app initializes, then
  // dismiss it once the node registry + settings have resolved (both settle even
  // offline, so the loader never hangs waiting on the backend).
  const bootDoneRef = useRef(false);
  useEffect(() => {
    bootProgress(settingsReady ? 70 : 55, t('boot.loadingSettings'));
  }, [settingsReady, t]);
  useEffect(() => {
    if (!objectInfoLoading) bootProgress(90, t('boot.loadingNodes'));
  }, [objectInfoLoading, t]);
  useEffect(() => {
    if (bootDoneRef.current) return;
    if (settingsReady && !objectInfoLoading) {
      bootDoneRef.current = true;
      bootProgress(100, t('boot.ready'));
      bootDone();
    }
  }, [settingsReady, objectInfoLoading, t]);

  const consoleActionCopy = useMemo(() => makeConsoleActionCopy(t), [t]);

  // Offer a new desktop version once per launch. No-op in the browser.
  //
  // Two paths to the same notification:
  //   1. The Rust layer emits "app:update-available" at startup — before the
  //      Python backend is ready — so the prompt appears as soon as the SPA
  //      loads rather than after the full WSL2/backend warm-up. This is the
  //      normal fast path.
  //   2. The legacy useEffect call handles the edge case where the event fired
  //      before the listener was registered (unlikely — the event is sent after
  //      a network round-trip — but possible on very fast machines) and the
  //      case where the app runs in a context without a Tauri host.
  useEffect(() => {
    const tauri = (window as unknown as { __TAURI__?: { event?: { listen?: Function } } }).__TAURI__;
    const listenFn = tauri?.event?.listen;
    let unlisten: (() => void) | undefined;
    if (listenFn) {
      // Listen for the early Rust-side check result. The promise resolves
      // with an unlisten function; we call it on cleanup.
      void (listenFn as Function)('app:update-available', (event: { payload: { available: boolean; version?: string; notes?: string; currentVersion?: string } }) => {
        const status = event.payload;
        if (status.available && status.version) {
          void offerUpdateOnStartup(t);
        }
      }).then((fn: () => void) => { unlisten = fn; });
    } else {
      // No Tauri host (browser / cloud editor): fall back to the direct check.
      void offerUpdateOnStartup(t);
    }
    return () => { unlisten?.(); };
    // Deliberately once.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  // Cloud-launch config (auto-login + account snapshot). No-op in local mode.
  const { cloudConfig, cloudMode, editorMode, syncClerkIdentity } = useCloudConfig();
  useEffect(() => {
    if (!editorMode || !cloudLoadError) {
      toast.dismiss('cloud-workflow-load-error');
      return;
    }
    toast.show({
      id: 'cloud-workflow-load-error', tone: 'error', duration: 0, dismissible: true,
      title: t('cloudSave.loadFailedTitle'),
      message: t('cloudSave.loadFailedMessage'),
      actions: [{ label: t('cloudSave.newWorkflow'), onClick: () => void newCloudWorkflow(), dismiss: true }],
    });
  }, [editorMode, cloudLoadError, newCloudWorkflow, t]);
  // True once /api/config has resolved (success or fallback). Host-only boot
  // polls wait for this so they don't fire in the sub-second window before
  // editorMode is known — otherwise the cloud editor briefly hits host-only
  // endpoints (/host_status, /queue, /history, /system_stats) the Lambda can't
  // serve. `null` = not yet fetched.
  const configResolved = cloudConfig !== null;
  // Host-only features run only in a resolved, non-editor config, and never
  // for a guest of someone else's host: that host refuses its event stream,
  // its queue and its status to them.
  const hostGuest = isTunnelGuest(cloudConfig);
  const hostFeaturesEnabled = configResolved && !editorMode && !hostGuest;
  // Optional Clerk sign-in for self-host when a publishable key is configured
  // and we are not in cloud auto-login mode. No-op otherwise.
  const clerk = useClerkAuth(syncClerkIdentity);
  const authUser = useAtomValue(authUserAtom);
  // The backend's collaboration switch follows the session, off at every start.
  useCollabBackendSwitch();

  const canvasRef = useRef<WorkflowCanvasRef>(null);
  // The open tabs as they are now, for work that outlives a render.
  const workflowsStateRef = useRef(workflows);
  workflowsStateRef.current = workflows;
  const doi = useDoiFlow({
    editorMode, configResolved, catalogueLoaded: !objectInfoLoading, cloudRestored, objectInfo,
    signedIn: Boolean(authUser), cloudConfig, workflowsRef: workflowsStateRef,
    addWorkflow, addCloudWorkflow, setWorkflow, updateWorkflow, saveCloudWorkflowNow, canvasRef, t,
  });

  const activeWorkflowId = activeWorkflow.id;

  const cloudInviteSession = useAtomValue(cloudInviteSessionAtom);
  const browserStorageScope = useMemo(() => resolveBrowserStorageScope(
    cloudConfig, Boolean(cloudInviteSession && !cloudInviteSession.member),
  ), [cloudConfig, cloudInviteSession]);
  const browserStorageOwnership = useOwnershipEpoch(browserStorageScope.identity, authUser?.id ?? null,
    cloudInviteSession && !cloudInviteSession.member ? cloudInviteSession : null);
  const browserStorageScopeRef = useRef(browserStorageOwnership);
  browserStorageScopeRef.current = browserStorageOwnership;
  useOwnRunStorage(browserStorageScope.storageSuffix);
  const guestSessionForWorkflow = (
    cloudInviteSession
    && cloudInviteSession.workflowId === activeWorkflowId
  ) ? cloudInviteSession : null;
  const collabViewerReadOnly = Boolean(
    guestSessionForWorkflow && !guestSessionForWorkflow.member && guestSessionForWorkflow.role === 'viewer'
  );

  // Who this person is to collaborators, and whether the open tab is in a room.
  // The session itself runs in the collaboration unit, loaded on first use; the
  // open tab's edits are handed to its room through collabRoom.
  const currentUser = useEditorIdentity(activeWorkflowId);
  const collabWanted = useCollabWanted();
  const { Unit: CollabLayer, dismiss: dismissCollabUnit } = useCollabUnit();
  const collabSessionActive = useAtomValue(collabRoomIdAtom) === activeWorkflowId;
  useDeepLinkJoin();

  const activeWorkflowRef = useRef(activeWorkflow);
  const dirtyIdsRef = useRef(dirtyIds);
  const activeIndexRef = useRef(activeIndex);
  activeIndexRef.current = activeIndex;

  useEffect(() => { activeWorkflowRef.current = activeWorkflow; }, [activeWorkflow]);
  useEffect(() => { dirtyIdsRef.current = dirtyIds; }, [dirtyIds]);

  // What the collaboration unit reads of the tabs: a room is tied to its
  // workflow, so it finds its tab by workflow id, never by what is on screen.
  const getOpenTabs = useCallback(() => ({
    workflows: workflowsStateRef.current, activeIndex: activeIndexRef.current, unsaved: dirtyIdsRef.current,
  }), []);
  // A shared workflow that fills an empty tab is framed once its nodes are
  // measured; the canvas leaves an empty tab at 100 % and never fits on a
  // local first node.
  const frameRoomWorkflow = useCallback((workflowId: string) => {
    canvasRef.current?.frameWorkflow(workflowId);
  }, []);

  // Comments are part of the workflow (persisted with it) and sync in real time
  // through the room's document when a session is active.
  const workflowComments = useMemo<Comment[]>(() => activeWorkflow.comments ?? [], [activeWorkflow.comments]);

  const applyComments = useCallback((next: Comment[]) => {
    collabRoom.current?.onCommentsChanged(next);
    editWorkflow(activeIndex, { comments: next });
  }, [activeIndex, editWorkflow]);

  const handleAddComment = useCallback((content: string, nodeId: string | null, parentId: string | null) => {
    const now = new Date().toISOString();
    const comment: Comment = {
      id: createWorkflowId(),
      workflow_id: activeWorkflowId,
      node_id: nodeId,
      parent_id: parentId,
      user_id: currentUser.id,
      user_name: currentUser.name,
      user_color: currentUser.color,
      content,
      resolved: false,
      created_at: now,
      updated_at: now,
      replies: [],
    };
    applyComments([...(activeWorkflow.comments ?? []), comment]);
  }, [activeWorkflow.comments, activeWorkflowId, currentUser, applyComments]);

  const handleResolveComment = useCallback((id: string) => {
    applyComments((activeWorkflow.comments ?? []).map(c => (c.id === id ? { ...c, resolved: true, updated_at: new Date().toISOString() } : c)));
  }, [activeWorkflow.comments, applyComments]);

  const handleDeleteComment = useCallback((id: string) => {
    applyComments((activeWorkflow.comments ?? []).filter(c => c.id !== id && c.parent_id !== id));
  }, [activeWorkflow.comments, applyComments]);

  const commentNodeName = useCallback((nodeId: string) => {
    const node = activeWorkflow.nodes.find(candidate => candidate.id === nodeId);
    return node ? nodeTitle(nodeId, { naming: { title: node.ui?.title, type: node.type }, objectInfo }) : null;
  }, [activeWorkflow.nodes, objectInfo]);

  // Host prerequisite status: listed in Issues, never announced at start.
  const setHostStatus = useSetAtom(hostStatusAtom);

  useEffect(() => {
    if (!hostFeaturesEnabled) return; // no host prerequisites in the cloud editor
    apiGet<unknown>('/api/host_status')
      .then(raw => {
        const result = safeValidateHostStatus(raw);
        if (result.ok) setHostStatus(result.value as HostStatus);
        else logError('host_status.validate', result.error);
      })
      .catch(() => { /* offline */ });
  }, [hostFeaturesEnabled]);

  // Cloud editor: the console logs live in volatile atom state, so a page
  // refresh wiped them. <CloudLogPersistence/> keeps a capped tail for an
  // authenticated user/team; the old unscoped cache has no provable owner and
  // is never restored.
  const cloudLogsKey = editorMode && (!cloudInviteSession || cloudInviteSession.member)
    ? cloudLogStorageKey(cloudConfig?.user?.id, cloudConfig?.team?.id)
    : null;
  const clearLogs = useCallback(() => {
    setLogs([]);
    if (cloudLogsKey) { try { localStorage.removeItem(cloudLogsKey); } catch { /* ignore */ } }
  }, [cloudLogsKey]);

  useCloudCredits({
    eligible: editorMode || (Boolean(authUser) && Boolean(cloudConfig?.accountUrl)),
    teamId: cloudConfig?.team?.id ?? null,
  });

  useRunQueueBootstrap(hostFeaturesEnabled);

  // History and pending edits are invalidated before an owner/document can paint.
  const getHistoryViewport = useCallback(() => canvasRef.current?.getViewport(), []);
  const {
    queuePatch: queueHistoryPatch, pushHistory, commitPatch: commitHistoryPatch, isCurrent: isCurrentHistory, undo, redo, canUndo, canRedo,
    begin: beginHistory, end: endHistory,
  } = useOwnedWorkflowHistory({
    owner: browserStorageOwnership,
    documentId: activeWorkflowId,
    workflow: activeWorkflow,
    getViewport: getHistoryViewport,
    apply: (state) => {
      collabRoom.current?.onNodesChanged(state.nodes);
      collabRoom.current?.onEdgesChanged(state.edges);
      collabRoom.current?.onGroupsChanged(state.groups);
      collabRoom.current?.onParametersChanged(state.parameters);
      editWorkflow(activeIndex, {
        nodes: state.nodes, edges: state.edges, groups: state.groups, parameters: state.parameters,
      });
      if (state.viewport) canvasRef.current?.setViewport(state.viewport);
    },
  });

  const [dryRunPreview, setDryRunPreview] = useState(false);
  const [resumeCheckpoint, setResumeCheckpoint] = useState<{
    label: string;
    checkpoint: CheckpointRecord;
  } | null>(null);

  const submitting = useAtomValue(runSubmittingAtom);
  const focusMode = useAtomValue(focusModeAtom);

  // Real-time run events. The cloud editor (editorMode) has no such socket —
  // it's served statically and the Lambda can't hold a WS — so it never
  // connects instead of retrying forever against /build/ws. A sign-in
  // reconnects; every attempt reads the current token.
  useWorkflowMessages();
  const authUserId = authUser?.id;
  useEffect(() => {
    if (!hostFeaturesEnabled) return;
    connectEvents(() => {
      const token = getToken();
      return appWebSocketUrl('/ws', token ? `?token=${encodeURIComponent(token)}` : '');
    });
    return closeEvents;
  }, [authUserId, hostFeaturesEnabled]);

  // Node titles and types for the console and the Runs panel, from every node
  // of every open tab, so lines and runs of earlier runs still name the nodes
  // whichever tab holds them. The map is rebuilt only when a name changes, not
  // on every edit, so the memoised run rows and log lines that read it stay.
  const nodeNamesKey = useMemo(() => nodeNamingKey(workflows), [workflows]);
  const nodeNames = useMemo(() => nodeNamingsOf(nodeNamesKey), [nodeNamesKey]);

  const [snapToGrid] = useSetting('bionodulo.snapToGrid');
  const [showMinimap] = useSetting('bionodulo.showMinimap');

  // An edit of the canvas, made from the workflow as last drawn.
  const updateActive = useCallback((partial: Partial<Workflow>) => {
    editWorkflow(activeIndex, partial);
  }, [activeIndex, editWorkflow]);

  const handleNodesChange = useCallback((nodes: WorkflowNode[]) => {
    if (!queueHistoryPatch({ nodes })) return;
    collabRoom.current?.onNodesChanged(nodes);
    updateActive({ nodes });
  }, [updateActive, queueHistoryPatch]);

  const handleEdgesChange = useCallback((edges: Workflow['edges']) => {
    if (!queueHistoryPatch({ edges })) return;
    collabRoom.current?.onEdgesChanged(edges);
    updateActive({ edges });
  }, [updateActive, queueHistoryPatch]);

  // Adds from outside the canvas (the Nodes panel, the palette, a drop, a
  // pasted file) go to the level on screen as one undo step.
  const addTarget = { activeWorkflowRef, commitHistoryPatch };
  useMediaPaste({ objectInfo, target: addTarget });

  const cloudRuns = useCloudRunMonitor({
    editorMode, cloudConfig, cloudInviteSession, cloudLogsKey, activeWorkflow, t,
  });

  const mcpHost = useMcpHostBridge({
    activeWorkflow, cloudRestored, cloudSaveStates, openCloudWorkflow, pollCloudRun: cloudRuns.poll, t,
  });

  // Run, Run selected, a sample sheet and Run on Cloud are one run path. The
  // desktop's Run on Cloud needs a cloud account first.
  const handleRunOnCloud = async () => {
    if (!authUser && !cloudConfig?.user) {
      if (clerk.clerkEnabled) clerk.openSignIn();
      else toast.info(t('console.actions.cloudSignInRequired'));
      openPanel('user');
      return;
    }
    if (!editorMode && !cloudConfig?.accountUrl) {
      toast.error(t('console.actions.cloudNotConfigured'));
      return;
    }
    await submitWorkflowRun({ workflow: activeWorkflow, mode: 'cloud' }, runHost);
  };
  const runHost: RunSubmissionHost = {
    editorMode, objectInfo, validate, resolve, submit: submitRun, cloudRuns,
    runOnCloud: editorMode ? undefined : () => { void handleRunOnCloud(); },
  };
  const runMode = editorMode ? 'cloud' : 'local';
  const runWholeWorkflow = (trigger?: 'auto') => submitWorkflowRun({
    workflow: activeWorkflow, mode: runMode, batch: getDefaultStore().get(batchCountAtom),
    dryRun: dryRunPreview, resumeCheckpoint: resumeCheckpoint?.checkpoint, trigger,
  }, runHost);
  const handleRun = () => runWholeWorkflow();
  // The queue modes run on their own: such a run is refused quietly, never with a panel or a question.
  const handleAutoRun = () => runWholeWorkflow('auto');
  const handleRunSelected = (nodeIds: string[]) => submitWorkflowRun({ workflow: activeWorkflow, mode: runMode, targetNodes: nodeIds }, runHost);
  const handleBatchSheetSubmit = (samples: SampleSheetRun[]) => submitWorkflowRun({ workflow: activeWorkflow, mode: runMode, samples }, runHost);

  const handleSaveSnippet = useCallback(async () => {
    if (browserStorageScope.mode === 'blocked') return;
    const selectedIds = canvasRef.current?.getSelectedNodeIds() ?? [];
    if (selectedIds.length === 0) {
      toast.info(t('snippets.selectAtLeastOne'));
      return;
    }
    const idSet = new Set(selectedIds);
    const snippetNodes = activeWorkflow.nodes.filter(n => idSet.has(n.id));
    const snippetEdges = activeWorkflow.edges.filter(e => idSet.has(e.from.node) && idSet.has(e.to.node));
    const defaultName = snippetNodes.length === 1
      ? t('snippets.singleDefaultName', { name: snippetNodes[0].ui?.title || snippetNodes[0].type })
      : t('snippets.multiDefaultName', { count: snippetNodes.length });
    const name = await promptDialog({
      title: t('snippets.savePromptTitle'),
      message: t('snippets.savePromptMessage'),
      inputLabel: t('snippets.savePromptInputLabel'),
      defaultValue: defaultName,
    });
    if (!name || browserStorageScopeRef.current !== browserStorageOwnership) return;
    saveWorkflowSnippet({ name, nodes: snippetNodes, edges: snippetEdges }, browserStorageScope);
    toast.success(t('snippets.savedTitle'), { message: t('snippets.savedMessage', { count: snippetNodes.length }) });
  }, [activeWorkflow, t, browserStorageScope, browserStorageOwnership]);

  const getCanvas = useCallback(() => canvasRef.current, []);
  const snippets = useInsertWorkflowSnippet({ storageScope: browserStorageScope, isCurrent: isCurrentHistory, getCanvas });

  // The camera each tab was left at, for the canvas to restore when the tab
  // is opened again, also after a reload.
  const viewports = useViewportPerTab();

  const handleCancelRun = useMemo(() => createCancelRunHandler({ consoleActionCopy, updateRun }), [consoleActionCopy]);

  const handleLoadRunWorkflow = useMemo(() => createLoadRunWorkflowHandler({
    consoleActionCopy, openCloudWorkflow, pollCloudRun: cloudRuns.poll, addWorkflow, editorMode, canvasRef,
  }), [addWorkflow, consoleActionCopy, editorMode, openCloudWorkflow, cloudRuns.poll]);

  const handleRetryRun = useMemo(() => createRetryRunHandler({
    consoleActionCopy, openCloudWorkflow, pollCloudRun: cloudRuns.poll, t,
  }), [consoleActionCopy, openCloudWorkflow, cloudRuns.poll, t]);

  const handleMoveRun = useMemo(() => createMoveRunHandler({ consoleActionCopy, getRuns, setRuns }), [consoleActionCopy]);

  const handleClearQueue = useMemo(() => createClearQueueHandler({ consoleActionCopy, getRuns, setRuns }), [consoleActionCopy]);

  const handleClearHistory = useMemo(() => createClearHistoryHandler({ consoleActionCopy, setRuns }), [consoleActionCopy]);

  const handleDeleteHistoryEntry = useMemo(() => createDeleteHistoryEntryHandler({ consoleActionCopy, setRuns }), [consoleActionCopy]);

  const templates = useTemplateActions({
    editorMode, linkReady: settingsReady && configResolved && (!editorMode || cloudRestored), objectInfo,
    workflowsRef: workflowsStateRef, activeWorkflowRef, dirtyIdsRef, activeIndex, activeWorkflowId, collabSessionActive,
    storageScope: browserStorageScope, storageOwner: browserStorageOwnership, storageOwnerRef: browserStorageScopeRef,
    setWorkflow, addWorkflow, setActiveIndex, canvasRef, t,
  });

  const handleRenameTab = useCallback((index: number, name: string) => {
    updateWorkflow(index, { name });
  }, [updateWorkflow]);

  const handleDuplicateTab = useCallback((index: number) => {
    const wf = workflows[index];
    if (!wf) return;
    const copyId = addWorkflow(duplicateWorkflow(wf, createWorkflowId(), wf.name || t('common.untitled')), { distinctName: true });
    foreignContent.copy(wf.id, copyId);
  }, [workflows, addWorkflow, t]);

  const handleReorderTabs = useCallback((from: number, to: number) => {
    reorderWorkflows(from, to);
  }, [reorderWorkflows]);

  // Ctrl+S: the local editor stores every tab as it is edited, so a person
  // asking to save gets a file; the cloud editor saves the row now.
  // The export formats are loaded on first use (they include the PNG writer).
  const saveLocalCopy = useCallback(async (wf: Workflow) => {
    workflowDocuments.flush();
    const { downloadWorkflowJson } = await import('./features/export/exportSpecs');
    const filename = downloadWorkflowJson(wf);
    markSaved(wf);
    toast.success(t('workflowTabs.savedCopy', { name: filename }));
  }, [markSaved, t]);
  const saveLocalCopies = useCallback(async (wfs: readonly Workflow[]) => {
    workflowDocuments.flush();
    const { downloadWorkflowsArchive } = await import('./features/export/exportSpecs');
    const filename = downloadWorkflowsArchive(wfs);
    wfs.forEach(markSaved);
    toast.success(t('workflowTabs.savedCopy', { name: filename }));
  }, [markSaved, t]);
  const saveTab = useCallback(async (id: string) => {
    const wf = workflowsStateRef.current.find(open => open.id === id);
    if (!wf) return;
    if (!editorMode) {
      await saveLocalCopy(wf);
      return;
    }
    // What a save cannot do now is said instead: nobody is signed in, or
    // the row was overtaken or deleted (its tab menu has the way out).
    const state = saveStateOf(id);
    if (state === 'signedOut' || state === 'conflict' || state === 'gone') {
      toast.warning(t(state === 'signedOut' ? 'workflowTabs.save.signedOut'
        : state === 'conflict' ? 'workflowTabs.save.conflict' : 'workflowTabs.save.gone'));
      return;
    }
    // A draft whose row is not there yet is created now.
    if (!isCloudRow(id)) {
      retryCloudSave(id);
      return;
    }
    try {
      await saveCloudWorkflowNow(wf);
      toast.success(t('workflowTabs.savedToCloud'));
    } catch (error) {
      toast.error(t('cloudSave.failedTitle'), { message: error instanceof Error ? error.message : String(error) });
    }
  }, [editorMode, saveLocalCopy, saveStateOf, isCloudRow, retryCloudSave, saveCloudWorkflowNow, t]);

  // Every way of closing tabs (tab strip, its context menu, the palette and
  // the keys) closes a tab whose work is stored without a question, asks once
  // per batch about the others, and remembers what it closed.
  // A local tab that waits for its write is written; anything this browser
  // cannot keep once closed is kept as a downloaded copy.
  const keptAsDownload = (state: TabSaveState, unkept: boolean) => (editorMode ? unkept && state === 'saved' : state !== 'pending');
  const tabCloseHost = (): TabCloseHost => ({
    workflows: workflowsStateRef.current,
    scope: browserStorageScope,
    t,
    cloud: editorMode,
    saveStateOf,
    isCloudRow,
    save: async (wf, state, unkept) => {
      if (keptAsDownload(state, unkept)) await saveLocalCopy(wf);
      else if (!editorMode) workflowDocuments.flush();
      else if (state === 'conflict' || state === 'gone') await saveAsCopy(wf.id);
      else if (state !== 'signedOut') await saveCloudWorkflowNow(wf);
    },
    keptAsDownload,
    saveCopies: saveLocalCopies,
    close: closeTabs,
    reopen: reopenTabs,
  });
  const requestCloseTabs = async (ids: readonly string[]) => {
    const { closeWorkflowTabs } = await import('./features/workflow/closeTabs');
    await closeWorkflowTabs(ids, tabCloseHost());
  };
  const reopenClosedTab = async (key?: string) => {
    const scope = browserStorageScope;
    const closed = getClosedTabs(scope);
    const entry = key ? closed.find(candidate => candidate.key === key) : closed[0];
    if (!entry) return;
    const { takeClosedTabs } = await import('./features/workflow/closedTabWrites');
    await reopenTabs(takeClosedTabs([entry.key], scope));
  };

  const openCommandDialog = (dialog: CommandDialog) => {
    if (dialog === 'bulkParams') openModal('bulkParams', { nodeIds: canvasRef.current?.getSelectedNodeIds() ?? [] });
    // The picker lists cloud workflows: there are none to list on a local host.
    else if (dialog !== 'openWorkflow' || editorMode) openModal(dialog);
  };
  // What commands may do to the editor. Built on every render and published
  // after every commit, so a command always runs this render's handlers.
  const commandServices: CommandServices = {
    runWorkflow: handleRun,
    runOnCloud: handleRunOnCloud,
    newWorkflow: createNewWorkflowTab({ editorMode, newCloudWorkflow, addTab }),
    closeActiveWorkflow: () => requestCloseTabs([activeWorkflow.id]),
    duplicateActiveWorkflow: () => handleDuplicateTab(activeIndex),
    renameActiveWorkflow: name => handleRenameTab(activeIndex, name),
    getActiveWorkflow: () => activeWorkflow,
    saveSnippet: handleSaveSnippet,
    listSnippets: snippets.list,
    insertSnippet: snippets.insert,
    clearQueue: handleClearQueue,
    clearLogs,
    openDialog: openCommandDialog,
    // The layout's own actions: the console and the runs drawer are atoms the
    // shell renders from.
    togglePanel,
    openNodeSearch,
    toggleConsole,
    toggleRunsDrawer,
    toggleAI: toggleAIDrawer,
    toggleFocusMode,
    undo,
    redo,
    canUndo,
    canRedo,
    toggleSetting: key => setSetting(key, !getSetting(key)),
    addNode: meta => createAddNodeFromPalette({ meta, ...addTarget, isCurrentHistory })(),
    nodeCatalog: () => objectInfo,
    recentWorkflows: () => getRecentWorkflows(browserStorageScope),
    openRecentWorkflow: templates.openRecent,
    saveCopy: saveTab,
    closedTabs: () => getClosedTabs(browserStorageScope),
    reopenClosedTab,
    loadLatest: id => { void loadLatest(id); },
    saveMineAsCopy: saveAsCopy,
  };
  const signedIn = Boolean(cloudConfig?.user) || Boolean(authUser);
  useLayoutEffect(() => {
    setCommandContext({
      editorMode,
      isDesktop: isDesktopApp(),
      signedIn,
      focusMode,
      submittingRun: submitting,
      readOnlyViewer: collabViewerReadOnly,
      hostGuest,
      activeWorkflowId: activeWorkflow.id ?? null,
      hasIssues,
      get hasSelection() { return (canvasRef.current?.getSelectedNodeIds().length ?? 0) > 0; },
      get canvas() { return canvasRef.current; },
      services: commandServices,
    });
  });
  // The built-in commands, the palette providers and the one key listener
  // live as long as the shell does.
  useLayoutEffect(() => {
    const uninstall = installAppCommands();
    return () => {
      uninstall();
      setCommandContext(null);
    };
  }, []);

  const latestWorkflowRef = useRef(activeWorkflow);
  useEffect(() => {
    latestWorkflowRef.current = activeWorkflow;
  }, [activeWorkflow]);

  useWorkflowSnapshot({ workflow: activeWorkflow, storageScope: browserStorageScope, objectInfo });

  // What a run of the open workflow is made of: a note's text, a frame's
  // title and the places of nodes are not part of it.
  const workflowResolveKey = useMemo(
    () => runContentKey({ id: activeWorkflow.id, nodes: activeWorkflow.nodes, edges: activeWorkflow.edges }),
    [activeWorkflow.id, activeWorkflow.nodes, activeWorkflow.edges],
  );

  // Auto-validate and resolve on workflow change. Notes, frames and reroutes
  // only draw and the backend executor already filters them out, so a
  // workflow that contains only those is treated as "empty" for
  // resolve/validate purposes. Someone else's host checks nothing for its
  // guest: it runs nothing of theirs.
  useEffect(() => {
    if (hostGuest) return;
    if (!(latestWorkflowRef.current.nodes || []).some(node => !isDrawingOnly(node))) {
      clearResolveReport();
      return;
    }
    const timer = setTimeout(() => {
      const workflow = latestWorkflowRef.current;
      validate(workflow);
      void resolve(workflow);
    }, 2000);
    return () => clearTimeout(timer);
  }, [workflowResolveKey, validate, resolve, clearResolveReport, hostGuest]);

  const latestRun = useAtomValue(latestRunAtom);
  // A tab in a room, or holding content from a room or the assistant, is run by a press only.
  const queuePause = useQueuePause(activeWorkflow.id);
  const { queueMode, setQueueMode } = useQueueMode({
    enabled: !editorMode && !hostGuest,
    contentKey: workflowResolveKey,
    submitting,
    paused: queuePause !== null,
    activeNodes: activeWorkflow.nodes,
    latestRun,
    activeWorkflowId: activeWorkflow.id,
    triggerRun: handleAutoRun,
  });

  // A tab switch drops the previous tab's dependency report.
  useEffect(() => {
    clearResolveReport();
  }, [activeIndex, clearResolveReport]);

  const workflowNamesKey = useMemo(() => workflowNameSignature(workflows), [workflows]);
  const workflowTabs = useMemo(() => workflows.map(wf => ({
    id: wf.id,
    name: wf.name || t('common.untitled'),
    save: tabSaves.get(wf.id) ?? SAVED,
  })), [workflowNamesKey, t, tabSaves]);
  // What would stop a run of the open tab, or stopped its last one: the Issues
  // panel, the marks on the canvas and the run gate read it.
  useIssueSources({
    workflow: activeWorkflow, objectInfo, resolveReport, resolve,
    localHost: hostFeaturesEnabled, hostChecks: hostFeaturesEnabled && !cloudMode,
  });
  const missingDependencyNodeIds = useAtomValue(missingToolNodeIdsAtom);
  const hasIssues = useAtomValue(issueCountAtom) > 0;
  // The canvas paints the node statuses of one run (canvasRunAtom); which one
  // depends on the open workflow and the graphs this session's cloud runs were
  // submitted from.
  const setCanvasRunScope = useSetAtom(canvasRunScopeAtom);
  useLayoutEffect(() => {
    setCanvasRunScope({ workflow: activeWorkflow, editorMode, cloudSources: cloudRuns.canvasSources });
  }, [activeWorkflow, editorMode, setCanvasRunScope, cloudRuns.canvasSources]);
  // Run messages name nodes the way the canvas does and can point it at them.
  useEffect(() => {
    runFeedback.setHost({
      nodeTitle: (nodeId, nodeType) => {
        const node = activeWorkflowRef.current.nodes.find(candidate => candidate.id === nodeId);
        const type = node?.type ?? nodeType;
        return node?.ui?.title || (type ? objectInfo[type]?.display_name : undefined) || type;
      },
      showNode: nodeId => { void locateNode({ nodeId }); },
      showResults: runId => {
        const run = getRuns().find(candidate => candidate.run_id === runId);
        const onCanvas = new Set(activeWorkflowRef.current.nodes.map(node => node.id));
        const done = new Set(run?.node_statuses
          .filter(node => node.status === 'completed' || node.status === 'cached')
          .map(node => node.node_id));
        // The last step of the run is where its result is.
        const last = [...(run?.execution_plan ?? [])].reverse().find(nodeId => done.has(nodeId) && onCanvas.has(nodeId));
        if (last) void locateNode({ nodeId: last });
        else setRunsDrawerOpen(true);
      },
      showConsole: (runId, nodeId) => (runId ? showRunLog(runId, nodeId) : showConsole()),
    });
    return () => runFeedback.setHost(null);
  }, [objectInfo]);
  // A node renders an inline preview when it registered one under its own id
  // (image_preview, html_preview, table_preview, text_preview, and any
  // analysis node that self-registers a summary), branching by file extension.
  // For the wired image_preview/html_preview nodes we also fall back to the
  // upstream producer's auto-registered output for backward compatibility.
  const knownWorkflowNames = useMemo(() => Object.fromEntries(
    workflows.filter(workflow => workflow.id).map(workflow => [workflow.id!, workflow.name || t('common.untitled')]),
  ), [t, workflowNamesKey]);
  // What the rail panels show and act on.
  const panelHost: PanelHostContext = {
    objectInfo,
    objectInfoLoading,
    objectInfoError: objectInfoError ? t('objectInfo.loadErrorMessage') : null,
    retryObjectInfo: () => { void refreshObjectInfo(); },
    addNode: meta => {
      addNodesToActiveWorkflow(addTarget, [createNodeFromMeta(meta, { select: true })]);
    },
    addGeneratedNode: async nodeId => {
      const meta = await registerNode(nodeId);
      addNodesToActiveWorkflow(addTarget, [createNodeFromMeta(meta, { select: true })]);
    },
    workflow: activeWorkflow,
    loadTemplate: templates.loadTemplate,
    importWorkflow: templates.importWorkflow,
    selectResumeCheckpoint: setResumeCheckpoint,
    clerkAuth: clerk,
  };

  return (
    <EditorShell
      overlays={(
        <>
          {editorMode && <CloudLogPersistence storageKey={cloudLogsKey} />}
          {doi.uploadRequest && <DoiUploadOverlay request={doi.uploadRequest} />}
          {collabWanted && (
            <LazySurface name={t('settings.section.collaboration')} onClose={dismissCollabUnit}>
              <CollabLayer
                workflowId={activeWorkflowId}
                workflowName={activeWorkflow.name}
                openWorkflowIds={workflows.map(workflow => workflow.id).join('\n')}
                getTabs={getOpenTabs}
                updateTab={updateWorkflow}
                applyRemoteTab={updateWorkflowFromRoom}
                addTab={addTab}
                showTab={setActiveIndex}
                openCloudWorkflow={openCloudWorkflow}
                setSharedWorkflow={setSharedWorkflow}
                frameWorkflow={frameRoomWorkflow}
                accountSignIn={clerk.clerkEnabled ? clerk.openSignIn : undefined}
              />
            </LazySurface>
          )}
        </>
      )}
      topBar={{
        queueMode,
        queuePause,
        onQueueModeChange: setQueueMode,
        dryRunPreview,
        onDryRunPreviewChange: setDryRunPreview,
        onHostFullscreen: mcpHost.onHostFullscreen,
        resumeCheckpointLabel: resumeCheckpoint?.label ?? null,
        onResumeCheckpointClear: () => setResumeCheckpoint(null),
        collab: { workflowId: activeWorkflowId, workflowNames: knownWorkflowNames },
      }}
      tabs={{
        tabs: workflowTabs,
        active: activeIndex,
        onChange: setActiveIndex,
        onClose: index => { const id = workflows[index]?.id; if (id) void requestCloseTabs([id]); },
        onCloseMany: ids => { void requestCloseTabs(ids); },
        onAdd: createNewWorkflowTab({ editorMode, newCloudWorkflow, addTab }),
        onRename: handleRenameTab,
        onDuplicate: handleDuplicateTab,
        onReorder: handleReorderTabs,
      }}
      runs={{
        onCancelRun: handleCancelRun,
        onRetryRun: handleRetryRun,
        onLoadRunWorkflow: handleLoadRunWorkflow,
        onDeleteHistoryEntry: editorMode ? undefined : handleDeleteHistoryEntry,
        onMoveRun: editorMode ? undefined : handleMoveRun,
        onClearQueue: editorMode ? undefined : handleClearQueue,
        onClearHistory: editorMode ? undefined : handleClearHistory,
        allowCompare: !editorMode,
        nodeNames,
        objectInfo,
        outputFolders: !editorMode,
      }}
      onCanvasDragOver={canvasDragOver}
      onCanvasDrop={createWorkspaceFileDrop({ objectInfo, canvasRef, ...addTarget, handleImport: templates.importWorkflow })}
      canvasEmpty={activeWorkflow.nodes.length === 0 && configResolved && (!editorMode || cloudRestored)}
      canvas={(
        // A node render bug costs the canvas, not the open tabs and their
        // unsaved edits; switching tabs retries.
        <ErrorBoundary name={t('errorBoundary.canvasName')} variant="panel" resetKeys={[activeWorkflowId]}>
          <WorkflowCanvas
            ref={canvasRef}
            nodes={activeWorkflow.nodes}
            edges={activeWorkflow.edges}
            objectInfo={objectInfo}
            workflowId={activeWorkflowId}
            workflowName={activeWorkflow.name}
            onNodesChange={handleNodesChange}
            onEdgesChange={handleEdgesChange}
            onPushHistory={pushHistory}
            onBeginHistory={beginHistory}
            onEndHistory={endHistory}
            snapToGrid={snapToGrid}
            showMinimap={showMinimap}
            missingDependencyNodeIds={missingDependencyNodeIds}
            onExecuteSelected={handleRunSelected}
            collabSessionActive={collabSessionActive}
            currentUserId={currentUser.id}
            currentUserName={currentUser.name}
            currentUserColor={currentUser.color}
            nodeComments={workflowComments}
            onAddComment={handleAddComment}
            onResolveComment={handleResolveComment}
            onDeleteComment={handleDeleteComment}
            savedViewport={viewports.savedViewport}
            onLeaveWorkflow={viewports.onLeaveWorkflow}
            onViewportChange={viewports.onViewportChange}
          />
        </ErrorBoundary>
      )}
      statusIsland={{ workflow: activeWorkflow, systemStats: hostFeaturesEnabled, doi: doi.telemetry }}
      console={{ onClearLogs: clearLogs, nodeNames, objectInfo, editorMode }}
      panelHost={panelHost}
      comments={{
        workflowId: activeWorkflowId,
        comments: workflowComments,
        currentUser,
        focusNode: nodeId => { void locateNode({ nodeId }); },
        nodeName: commentNodeName,
        onAddComment: handleAddComment,
        onResolveComment: handleResolveComment,
        onDeleteComment: handleDeleteComment,
      }}
      modalShell={{
        workflow: activeWorkflow,
        objectInfo,
        updateWorkflow: next => updateWorkflow(activeIndex, next),
        editNodes: nodes => {
          collabRoom.current?.onNodesChanged(nodes);
          editWorkflow(activeIndex, { nodes });
        },
        importWorkflow: templates.importWorkflow,
        applyWorkflow: templates.applyWorkflow,
        markExported: markSaved,
        submitBatch: handleBatchSheetSubmit,
        focusNode: nodeId => { void locateNode({ nodeId }); },
        openRecent: templates.openRecent,
        openCloudWorkflow: id => { void openCloudWorkflow(id); },
        newCloudWorkflow: () => { void newCloudWorkflow(); },
        closedTabScope: browserStorageScope,
        reopenClosedTab: key => { void reopenClosedTab(key); },
      }}
    />
  );
}
