// The editor: the open workflow tabs and the node catalogue, the feature slices
// that act on them, and the shell that draws them. Each slice reads and writes
// its own state; this component only hands one slice's results to the next.
import { useCallback, useEffect, useMemo, useRef } from 'react';
import { getDefaultStore, useAtomValue } from 'jotai';
import { useTranslation } from 'react-i18next';
import { useBootSequence } from './app/useBootSequence';
import { useCanvasEditing } from './app/useCanvasEditing';
import { useCollabLayer } from './app/useCollabLayer';
import { useCommandHost } from './app/useCommandHost';
import { useStartupToasts } from './app/useStartupToasts';
import { useStorageOwner } from './app/useStorageOwner';
import { useTabActions, useTabStrip } from './app/useTabActions';
import { useTabsNow } from './app/useTabsNow';
import { isTunnelGuest, useEditorIdentity } from './auth/identity';
import WorkflowCanvas, { type WorkflowCanvasRef } from './components/canvas/WorkflowCanvas';
import EditorShell from './components/layout/EditorShell';
import ErrorBoundary from './components/layout/ErrorBoundary';
import { DoiUploadOverlay } from './doi/DoiUploadOverlay';
import { addNodesToActiveWorkflow, createNodeFromMeta } from './features/canvasInput/createNode';
import { createAddNodeFromPalette } from './features/canvasInput/addNodeFromPalette';
import { guardFileDrops } from './features/canvasInput/fileDropGuard';
import { canvasDragOver, createWorkspaceFileDrop } from './features/canvasInput/workspaceFileDrop';
import { useCloudCredits } from './features/cloudRuns/useCloudCredits';
import { useCloudRunMonitor } from './features/cloudRuns/useCloudRunMonitor';
import { useWorkflowComments } from './features/comments/useWorkflowComments';
import { useDoiFlow } from './features/doi/useDoiFlow';
import { missingToolNodeIdsAtom } from './features/issues/issuesStore';
import { useWorkflowChecks } from './features/issues/useWorkflowChecks';
import { useMcpHostBridge } from './features/mcpHost/useMcpHostBridge';
import type { PanelHostContext } from './features/panels/panelRegistry';
import { CloudLogPersistence } from './features/runs/CloudLogPersistence';
import { QueueModeRunner } from './features/runs/QueueModeRunner';
import { useRunControls } from './features/runs/useRunControls';
import { useTemplateActions } from './features/templates/useTemplateActions';
import { useFollowSaved } from './features/workflow/useFollowSaved';
import { useWorkflowSnapshot } from './features/workflow/useWorkflowSnapshot';
import { cloudLogStorageKey } from './hooks/cloud/useCloudLogStorage';
import { useClerkAuth } from './hooks/cloud/useClerkAuth';
import { useCloudConfig } from './hooks/cloud/useCloudConfig';
import { useObjectInfo } from './hooks/data/useObjectInfo';
import { useRegistryNodeHydration } from './hooks/data/useRegistryNodeHydration';
import { usePaletteTheme } from './hooks/usePaletteTheme';
import { useInsertWorkflowSnippet } from './hooks/workflow/useInsertWorkflowSnippet';
import { useWorkflow } from './hooks/workflow/useWorkflow';
import { useSettingsReady } from './settings/store';
import { authUserAtom, cloudAccountReadyAtom } from './state/appAtoms';
import { collabRoomIdAtom, useCollabBackendSwitch } from './state/collabSession';
import { logError } from './state/logging';
import { setLogs, storedLogRunsAtom } from './state/logs';
import { usePublishOpenTab } from './state/openTab';
import { resumeCheckpointAtom } from './state/runAtoms';
import type { Workflow } from './types';
import { nodeNamingKey, nodeNamingsOf } from './utils/runDisplay';

export default function App() {
  const { t } = useTranslation();
  const settingsReady = useSettingsReady();
  const tabs = useWorkflow();
  const { workflows, activeIndex, activeWorkflow: workflow, editWorkflow, updateWorkflow, addWorkflow, openCloudWorkflow } = tabs;
  // The palette system applies the active palette and its light or dark class on load and on change.
  usePaletteTheme();
  useEffect(guardFileDrops, []);
  const { objectInfo, loading: objectInfoLoading, error: objectInfoError, refresh: refreshObjectInfo, registerNode } = useObjectInfo();
  const registry = useRegistryNodeHydration(workflows, objectInfo, registerNode);
  // Which inputs had another name before, for the workflows saved with it.
  const { normalizeAgain } = tabs;
  useEffect(() => {
    if (objectInfoLoading) return;
    import('./features/workflow/olderInputs').then(unit => unit.learnOlderInputs(objectInfo, normalizeAgain))
      .catch((error: unknown) => logError('workflow.olderInputs', error));
  }, [objectInfo, objectInfoLoading, normalizeAgain]);

  // The configuration (/api/config): null until it answered. Host-only polls
  // wait for it, so the hosted editor never asks for what only a host serves;
  // a guest of someone else's host is refused its event stream, queue and status.
  const { cloudConfig, editorMode, signedOut, syncClerkIdentity } = useCloudConfig();
  const configResolved = cloudConfig !== null;
  const hostGuest = isTunnelGuest(cloudConfig);
  const hostFeaturesEnabled = configResolved && !editorMode && !hostGuest;
  // Optional Clerk sign-in for a self-hosted editor with a publishable key.
  const clerk = useClerkAuth(syncClerkIdentity);
  const authUser = useAtomValue(authUserAtom);
  // The backend's collaboration switch follows the session, off at every start.
  useCollabBackendSwitch();
  useStartupToasts({
    registryRestoreFailures: registry.failures, retryRegistryRestore: registry.retry, catalogueError: objectInfoError,
    refreshCatalogue: refreshObjectInfo, cloudLoadFailure: editorMode ? tabs.cloudLoadError : 0, newCloudWorkflow: tabs.newCloudWorkflow, t,
  });
  // Who is not signed in has no cloud tabs to wait for.
  const cloudRestored = tabs.cloudRestored || signedOut;
  const boot = useBootSequence({
    settingsReady, catalogueLoaded: !objectInfoLoading, configResolved, editorMode, cloudRestored,
    hostFeaturesEnabled, authUserId: authUser?.id, t,
  });

  const canvasRef = useRef<WorkflowCanvasRef>(null);
  const tabsNow = useTabsNow(workflows, activeIndex, tabs.dirtyIds);
  const doi = useDoiFlow({
    editorMode, configResolved, catalogueLoaded: !objectInfoLoading, cloudRestored, objectInfo,
    signedIn: Boolean(authUser), cloudConfig, workflowsRef: tabsNow.workflowsRef, addWorkflow, addCloudWorkflow: tabs.addCloudWorkflow,
    setWorkflow: tabs.setWorkflow, updateWorkflow, saveCloudWorkflowNow: tabs.saveCloudWorkflowNow, canvasRef, t,
  });

  const storage = useStorageOwner(cloudConfig, authUser?.id ?? null);
  const invite = storage.memberScope.invite;
  const viewerOnly = Boolean(invite && invite.workflowId === workflow.id && !invite.member && invite.role === 'viewer');
  const currentUser = useEditorIdentity(workflow.id);
  const collabSessionActive = useAtomValue(collabRoomIdAtom) === workflow.id;

  // An edit of the open tab, made from it as last drawn.
  const edit = useCallback((partial: Partial<Workflow>) => editWorkflow(activeIndex, partial), [activeIndex, editWorkflow]);
  const comments = useWorkflowComments({ workflow, currentUser, objectInfo, edit });
  const canvas = useCanvasEditing({ owner: storage.owner, workflow, objectInfo, edit, canvasRef });

  // The console's lines of the hosted editor are kept per account and team (CloudLogPersistence).
  const member = storage.memberScope.member;
  const cloudLogsKey = editorMode && member ? cloudLogStorageKey(member.userId, member.teamId) : null;
  const clearLogs = useCallback(() => {
    setLogs([]);
    getDefaultStore().set(storedLogRunsAtom, []);
    if (cloudLogsKey) { try { localStorage.removeItem(cloudLogsKey); } catch { /* storage blocked */ } }
  }, [cloudLogsKey]);
  useCloudCredits({
    eligible: useAtomValue(cloudAccountReadyAtom), teamId: cloudConfig?.team?.id ?? null, accountId: editorMode ? null : authUser?.id ?? null,
  });

  const cloudRuns = useCloudRunMonitor({ editorMode, cloudConfig, cloudInviteSession: invite, cloudLogsKey, activeWorkflow: workflow, t });
  const mcpHost = useMcpHostBridge({
    activeWorkflow: workflow, cloudRestored: tabs.cloudRestored, cloudSaveStates: tabs.cloudSaveStates,
    teamId: cloudConfig?.team?.id, openCloudWorkflow, cloudRuns, t,
  });
  useFollowSaved({
    rows: tabs.cloudRows, restored: tabs.cloudRestored, member, id: workflow.id, workflows: tabsNow.workflowsRef, readRuns: mcpHost.readRuns ?? cloudRuns.takeStartedElsewhere,
  });
  // Node titles and types for the console and the Runs panel, from every node
  // of every open tab: rebuilt only when a name changes, not on every edit.
  const nodeNamesKey = useMemo(() => nodeNamingKey(workflows), [workflows]);
  const nodeNames = useMemo(() => nodeNamingsOf(nodeNamesKey), [nodeNamesKey]);
  const runs = useRunControls({
    editorMode, objectInfo, workflow, submission: { validate: tabs.validate, resolve: tabs.resolve, submit: tabs.submitRun },
    cloudRuns, openCloudWorkflow, addWorkflow, canvasRef, nodeNames, t,
    cloudAccount: {
      signedIn: (editorMode ? Boolean(authUser) : authUser?.kind === 'account') || Boolean(cloudConfig?.user),
      configured: Boolean(cloudConfig?.accountUrl),
      signInDialog: clerk.clerkEnabled ? clerk.openSignIn : null,
    },
  });

  const getCanvas = useCallback(() => canvasRef.current, []);
  const snippets = useInsertWorkflowSnippet({ storageScope: storage.scope, isCurrent: canvas.history.isCurrent, getCanvas });
  const templates = useTemplateActions({
    editorMode, linkReady: settingsReady && boot.openTabsKnown, objectInfo, workflowsRef: tabsNow.workflowsRef,
    activeWorkflowRef: canvas.workflowRef, dirtyIdsRef: tabsNow.dirtyIdsRef, activeIndex, activeWorkflowId: workflow.id,
    collabSessionActive, storageScope: storage.scope, storageOwner: storage.owner, storageOwnerRef: storage.ownerRef,
    setWorkflow: tabs.setWorkflow, addWorkflow, setActiveIndex: tabs.setActiveIndex, canvasRef, t,
  });
  const tabActions = useTabActions({
    editorMode, workflowsRef: tabsNow.workflowsRef, storageScope: storage.scope, saveStateOf: tabs.saveStateOf,
    isCloudRow: tabs.isCloudRow, markSaved: tabs.markSaved, saveCloudWorkflowNow: tabs.saveCloudWorkflowNow,
    retryCloudSave: tabs.retryCloudSave, saveAsCopy: tabs.saveAsCopy, addTab: tabs.addTab, newCloudWorkflow: tabs.newCloudWorkflow,
    addWorkflow, updateWorkflow, reorderWorkflows: tabs.reorderWorkflows, closeTabs: tabs.closeTabs, reopenTabs: tabs.reopenTabs, t,
  });
  const strip = useTabStrip({ workflows, activeIndex, tabSaves: tabs.tabSaves, setActiveIndex: tabs.setActiveIndex, actions: tabActions, t });
  usePublishOpenTab({ workflow, workflowNames: strip.names, catalog: objectInfo });

  useCommandHost({
    editorMode, signedIn: Boolean(cloudConfig?.user) || Boolean(authUser), readOnlyViewer: viewerOnly, hostGuest, workflow,
    canvasRef, storageScope: storage.scope,
    services: {
      runWorkflow: runs.run, runOnCloud: runs.runOnCloud, runSampleSheet: runs.runSampleSheet, clearQueue: runs.clearQueue,
      newWorkflow: tabActions.newTab, closeActiveWorkflow: () => tabActions.closeTabs([workflow.id]),
      duplicateActiveWorkflow: () => tabActions.duplicateTab(activeIndex), renameActiveWorkflow: name => tabActions.renameTab(activeIndex, name),
      saveCopy: tabActions.saveTab, reopenClosedTab: tabActions.reopenClosedTab,
      saveSnippet: () => import('./hooks/workflow/saveSelectionAsSnippet').then(({ saveSelectionAsSnippet }) => saveSelectionAsSnippet({
        storageScope: storage.scope, owner: storage.owner, ownerRef: storage.ownerRef, canvas: canvasRef.current, t,
      })),
      listSnippets: snippets.list, insertSnippet: snippets.insert, clearLogs,
      undo: canvas.history.undo, redo: canvas.history.redo, canUndo: canvas.history.canUndo, canRedo: canvas.history.canRedo,
      addNode: meta => createAddNodeFromPalette({ meta, ...canvas.addTarget, isCurrentHistory: canvas.history.isCurrent })(),
      nodeCatalog: () => objectInfo, openRecentWorkflow: templates.openRecent, importWorkflow: templates.importWorkflow,
      loadLatest: id => { void tabs.loadLatest(id); }, saveMineAsCopy: tabs.saveAsCopy, markExported: tabs.markSaved,
      editNodes: (nodes, edges) => { canvas.history.commitPatch(edges ? { nodes, edges } : { nodes }); },
      replaceOpenWorkflow: next => updateWorkflow(activeIndex, next), cloudRows: () => tabs.cloudRows,
      openCloudWorkflow: id => { void openCloudWorkflow(id); }, newCloudWorkflow: () => { void tabs.newCloudWorkflow(); },
    },
  });
  useWorkflowSnapshot({ workflow, storageScope: storage.scope, objectInfo });
  useWorkflowChecks({
    workflow, activeIndex, objectInfo, validate: tabs.validate, resolve: tabs.resolve, resolveReport: tabs.resolveReport,
    clearResolveReport: tabs.clearResolveReport, hostGuest, localHost: hostFeaturesEnabled, hostChecks: hostFeaturesEnabled,
  });
  const missingDependencyNodeIds = useAtomValue(missingToolNodeIdsAtom);
  const collabLayer = useCollabLayer({
    workflow, workflows, tabsNow, canvasRef, accountSignIn: clerk.clerkEnabled ? clerk.openSignIn : undefined,
    tabs: {
      updateTab: updateWorkflow, applyRemoteTab: tabs.updateWorkflowFromRoom, addTab: tabs.addTab, showTab: tabs.setActiveIndex,
      openCloudWorkflow, setSharedWorkflow: tabs.setSharedWorkflow,
    },
  });

  // What the rail panels show and act on.
  const panelHost: PanelHostContext = {
    objectInfo,
    objectInfoLoading,
    objectInfoError: objectInfoError ? t('objectInfo.loadErrorMessage') : null,
    retryObjectInfo: () => { void refreshObjectInfo(); },
    addNode: meta => { addNodesToActiveWorkflow(canvas.addTarget, [createNodeFromMeta(meta, { select: true })]); },
    addGeneratedNode: async nodeId => {
      const meta = await registerNode(nodeId);
      addNodesToActiveWorkflow(canvas.addTarget, [createNodeFromMeta(meta, { select: true })]);
    },
    workflow,
    loadTemplate: templates.loadTemplate,
    importWorkflow: templates.importWorkflow,
    // For the workflow that was open when it was chosen, also when its record arrives in another tab.
    selectResumeCheckpoint: selection => getDefaultStore().set(resumeCheckpointAtom, selection, workflow.id),
    clerkAuth: clerk,
  };

  return (
    <EditorShell
      overlays={(
        <>
          <QueueModeRunner triggerRun={runs.runAuto} />
          {editorMode && <CloudLogPersistence storageKey={cloudLogsKey} />}
          {doi.uploadRequest && <DoiUploadOverlay request={doi.uploadRequest} />}
          {collabLayer}
        </>
      )}
      onHostFullscreen={mcpHost.onHostFullscreen}
      tabs={strip.props}
      runs={runs.panel}
      onCanvasDragOver={canvasDragOver}
      onCanvasDrop={createWorkspaceFileDrop({ objectInfo, canvasRef, ...canvas.addTarget, handleImport: templates.importWorkflow })}
      canvasEmpty={workflow.nodes.length === 0 && boot.openTabsKnown}
      canvas={(
        // A node render bug costs the canvas, not the open tabs and their
        // unsaved edits; switching tabs retries.
        <ErrorBoundary name={t('errorBoundary.canvasName')} variant="panel" resetKeys={[workflow.id]}>
          <WorkflowCanvas
            ref={canvasRef}
            {...canvas.canvasProps}
            missingDependencyNodeIds={missingDependencyNodeIds}
            onExecuteSelected={runs.runSelected}
            collabSessionActive={collabSessionActive}
            currentUserId={currentUser.id}
            currentUserName={currentUser.name}
            currentUserColor={currentUser.color}
            nodeComments={workflow.comments}
            onAddComment={comments.onAddComment}
            onResolveComment={comments.onResolveComment}
            onDeleteComment={comments.onDeleteComment}
          />
        </ErrorBoundary>
      )}
      statusIsland={{ workflow, systemStats: hostFeaturesEnabled, doi: doi.telemetry }}
      console={{ onClearLogs: clearLogs, nodeNames, objectInfo, editorMode }}
      panelHost={panelHost}
      applyWorkflow={templates.applyWorkflow}
      comments={comments}
    />
  );
}
