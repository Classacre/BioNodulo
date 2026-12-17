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
import { isDesktopApp } from './utils/appUpdate';
import { useObjectInfo } from './hooks/data/useObjectInfo';
import { useRegistryNodeHydration } from './hooks/data/useRegistryNodeHydration';
import { useQueueMode } from './hooks/workflow/useQueueMode';
import { useWorkflow } from './hooks/workflow/useWorkflow';
import type { CheckpointRecord } from './hooks/workflow/useWorkflowRuntimeArtifacts';
import { useOwnedWorkflowHistory } from './hooks/workflow/useOwnedWorkflowHistory';
import { useOwnershipEpoch } from './state/ownership';
import { useInsertWorkflowSnippet } from './hooks/workflow/useInsertWorkflowSnippet';
import { saveWorkflowSnippet } from './state/workflowSnippets';
import { useCloudConfig } from './hooks/cloud/useCloudConfig';
import { useClerkAuth } from './hooks/cloud/useClerkAuth';
import { usePaletteTheme } from './hooks/usePaletteTheme';
import { getRecentWorkflows } from './state/recentWorkflows';
import { getClosedTabs } from './features/workflow/closedTabs';
import { SAVED } from './features/workflow/saveState';
import { resolveBrowserStorageScope } from './utils/browserStorageScope';
import { isDrawingOnly } from './utils/drawingOnly';
import { createWorkflowId } from './utils/workflowId';
import { useOwnRunStorage } from './features/runs/runOwnership';
import { runContentKey, useQueuePause } from './features/runs/foreignContent';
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
import { useCloudCredits } from './features/cloudRuns/useCloudCredits';
import { useCloudRunMonitor } from './features/cloudRuns/useCloudRunMonitor';
import { createAddNodeFromPalette } from './features/canvasInput/addNodeFromPalette';
import { addNodesToActiveWorkflow, createNodeFromMeta } from './features/canvasInput/createNode';
import { useMediaPaste } from './features/canvasInput/useMediaPaste';
import { canvasDragOver, createWorkspaceFileDrop } from './features/canvasInput/workspaceFileDrop';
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
import { setLogs } from './state/logs';
import { nodeNamingKey, nodeNamingsOf, nodeTitle } from './utils/runDisplay';
import { canvasRunScopeAtom, getRuns, latestRunAtom, setRuns, updateRun } from './state/runs';
import { runFeedback } from './features/runFeedback/runFeedback';
import { isTunnelGuest, useEditorIdentity } from './auth/identity';
import { authUserAtom } from './state/appAtoms';
import {
  collabRoom, collabRoomIdAtom, useCollabBackendSwitch, useCollabUnit, useCollabWanted,
} from './state/collabSession';
import { focusModeAtom } from './state/layoutAtoms';
import { batchCountAtom, runSubmittingAtom } from './state/runAtoms';
import { openModal } from './features/modals/modalRegistry';
import { useTemplateActions } from './features/templates/useTemplateActions';
import { useBootSequence } from './app/useBootSequence';
import { useCloudMemberScope } from './app/useCloudMemberScope';
import { useStartupToasts } from './app/useStartupToasts';
import { useTabActions } from './app/useTabActions';
import type { Workflow, WorkflowNode } from './types';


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

  // Cloud-launch config (auto-login + account snapshot). No-op in local mode.
  const { cloudConfig, cloudMode, editorMode, syncClerkIdentity } = useCloudConfig();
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
  useStartupToasts({
    registryRestoreFailures, retryRegistryRestore, catalogueError: objectInfoError, refreshCatalogue: refreshObjectInfo,
    cloudLoadFailed: editorMode && Boolean(cloudLoadError), newCloudWorkflow, t,
  });
  const boot = useBootSequence({
    settingsReady, catalogueLoaded: !objectInfoLoading, configResolved, editorMode, cloudRestored, hostFeaturesEnabled,
    authUserId: authUser?.id, t,
  });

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

  const memberScope = useCloudMemberScope(cloudConfig);
  const cloudInviteSession = memberScope.invite;
  const browserStorageScope = useMemo(
    () => resolveBrowserStorageScope(cloudConfig, memberScope.guestInvite !== null),
    [cloudConfig, memberScope.guestInvite],
  );
  const browserStorageOwnership = useOwnershipEpoch(browserStorageScope.identity, authUser?.id ?? null, memberScope.guestInvite);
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

  // Cloud editor: the console logs live in volatile atom state, so a page
  // refresh wiped them. <CloudLogPersistence/> keeps a capped tail for an
  // authenticated user/team; the old unscoped cache has no provable owner and
  // is never restored.
  const cloudLogsKey = editorMode && memberScope.member
    ? cloudLogStorageKey(memberScope.member.userId, memberScope.member.teamId)
    : null;
  const clearLogs = useCallback(() => {
    setLogs([]);
    if (cloudLogsKey) { try { localStorage.removeItem(cloudLogsKey); } catch { /* ignore */ } }
  }, [cloudLogsKey]);

  useCloudCredits({
    eligible: editorMode || (Boolean(authUser) && Boolean(cloudConfig?.accountUrl)),
    teamId: cloudConfig?.team?.id ?? null,
  });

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

  // What the Runs panel and the console do to runs.
  const handleCancelRun = useMemo(() => createCancelRunHandler({ updateRun }), []);
  const handleLoadRunWorkflow = useMemo(() => createLoadRunWorkflowHandler({
    openCloudWorkflow, pollCloudRun: cloudRuns.poll, addWorkflow, editorMode, canvasRef,
  }), [addWorkflow, editorMode, openCloudWorkflow, cloudRuns.poll]);
  const handleRetryRun = useMemo(() => createRetryRunHandler({ openCloudWorkflow, pollCloudRun: cloudRuns.poll }), [openCloudWorkflow, cloudRuns.poll]);
  const handleMoveRun = useMemo(() => createMoveRunHandler({ getRuns, setRuns }), []);
  const handleClearQueue = useMemo(() => createClearQueueHandler({ getRuns, setRuns }), []);
  const handleClearHistory = useMemo(() => createClearHistoryHandler({ setRuns }), []);
  const handleDeleteHistoryEntry = useMemo(() => createDeleteHistoryEntryHandler({ setRuns }), []);

  const templates = useTemplateActions({
    editorMode, linkReady: settingsReady && boot.openTabsKnown, objectInfo,
    workflowsRef: workflowsStateRef, activeWorkflowRef, dirtyIdsRef, activeIndex, activeWorkflowId, collabSessionActive,
    storageScope: browserStorageScope, storageOwner: browserStorageOwnership, storageOwnerRef: browserStorageScopeRef,
    setWorkflow, addWorkflow, setActiveIndex, canvasRef, t,
  });

  const tabActions = useTabActions({
    editorMode, workflowsRef: workflowsStateRef, storageScope: browserStorageScope, saveStateOf, isCloudRow, markSaved,
    saveCloudWorkflowNow, retryCloudSave, saveAsCopy, addTab, newCloudWorkflow, addWorkflow, updateWorkflow, reorderWorkflows,
    closeTabs, reopenTabs, t,
  });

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
    newWorkflow: tabActions.newTab,
    closeActiveWorkflow: () => tabActions.closeTabs([activeWorkflow.id]),
    duplicateActiveWorkflow: () => tabActions.duplicateTab(activeIndex),
    renameActiveWorkflow: name => tabActions.renameTab(activeIndex, name),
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
    saveCopy: tabActions.saveTab,
    closedTabs: () => getClosedTabs(browserStorageScope),
    reopenClosedTab: tabActions.reopenClosedTab,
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
        onClose: index => { const id = workflows[index]?.id; if (id) void tabActions.closeTabs([id]); },
        onCloseMany: ids => { void tabActions.closeTabs(ids); },
        onAdd: tabActions.newTab,
        onRename: tabActions.renameTab,
        onDuplicate: tabActions.duplicateTab,
        onReorder: tabActions.reorderTabs,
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
      canvasEmpty={activeWorkflow.nodes.length === 0 && boot.openTabsKnown}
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
        reopenClosedTab: key => { void tabActions.reopenClosedTab(key); },
      }}
    />
  );
}
