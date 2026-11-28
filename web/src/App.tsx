import type { DoiUploadRequest } from './doi/doiFlow';
import { DoiUploadOverlay } from './doi/DoiUploadOverlay';
import { EMPTY_DOI_TELEMETRY, type DoiTelemetry } from './components/layout/status-island/DoiTelemetryPanel';
import { useState, useCallback, useEffect, useLayoutEffect, useRef, useMemo } from 'react';
import { getDefaultStore, useAtomValue, useSetAtom } from 'jotai';
import { useTranslation } from 'react-i18next';
import EditorShell from './components/layout/EditorShell';
import ErrorBoundary, { LazySurface } from './components/layout/ErrorBoundary';
import WorkflowCanvas, { type WorkflowCanvasRef } from './components/canvas/WorkflowCanvas';

import { templateLinkFillsOpenTab, useConfirmTemplateReplace } from './components/panels/templateReplace';
import { cloudLogStorageKey } from './hooks/cloud/useCloudLogStorage';

import type { SampleSheetRun } from './components/modals/BatchSampleSheetModal';
import { promptDialog, toast } from './components/ui';
import { setCommandContext, type CommandDialog, type CommandServices } from './commands/context';
import { installAppCommands } from './commands/definitions';
import { getSetting, setSetting, useSetting, useSettingsReady } from './settings/store';
import { isDesktopApp, offerUpdateOnStartup } from './utils/appUpdate';
import { useObjectInfo } from './hooks/data';
import { useRegistryNodeHydration } from './hooks/data/useRegistryNodeHydration';
import { queueContentOpened, useQueueMode, useWorkflow, useWorkflowMessages } from './hooks/workflow';
import type { CheckpointRecord } from './hooks/workflow/useWorkflowRuntimeArtifacts';
import { useOwnedWorkflowHistory, useOwnershipEpoch } from './hooks/workflow/useOwnedWorkflowHistory';
import { useInsertWorkflowSnippet } from './hooks/workflow/useInsertWorkflowSnippet';
import { saveWorkflowSnippet } from './state/workflowSnippets';
import { useDeepLinkJoin } from './hooks/collab/useDeepLinkJoin';
import { useCloudConfig, useClerkAuth } from './hooks/cloud';
import { usePaletteTheme } from './hooks/usePaletteTheme';
import { logError } from './state/logging';
import { bootProgress, bootDone } from './state/bootLoader';
import { getRecentWorkflows, rememberRecentWorkflow, type RecentWorkflow } from './state/recentWorkflows';
import { getClosedTabs } from './features/workflow/closedTabs';
import type { TabCloseHost } from './features/workflow/closeTabs';
import { SAVED, type TabSaveState } from './features/workflow/saveState';
import { resolveBrowserStorageScope } from './utils/browserStorageScope';
import { renderRecentThumbnail } from './utils/workflowThumbnail';
import { duplicateWorkflow } from './utils/duplicateWorkflow';
import { readWorkflowFromHash, clearShareHash } from './utils/workflowShare';
import { makeConsoleActionCopy } from './utils/consoleActionCopy';
import { makeAppFileActionCopy } from './utils/appFileActionCopy';
import { isDrawingOnly } from './utils/drawingOnly';
import { createWorkflowId, withWorkflowId } from './utils/workflowId';
import { useOwnRunStorage } from './features/runs/runOwnership';
import { foreignContent, noteForeignContent, runContentKey, useQueuePause } from './features/runs/foreignContent';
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
import { NODE_DRAG_TYPE } from './features/canvasInput/nodeDrag';
import { createWorkspaceFileDrop } from './features/canvasInput/workspaceFileDrop';
import { workflowDocuments } from './features/workflow/documents';
import { createNewWorkflowTab } from './features/workflow/newWorkflowTab';
import { useWorkflowSnapshot } from './features/workflow/useWorkflowSnapshot';
import { useViewportPerTab } from './features/viewport/useViewportPerTab';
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
import { addRun, canvasRunScopeAtom, getRuns, latestRunAtom, setRuns, updateRun } from './state/runs';
import { runFeedback } from './features/runFeedback/runFeedback';
import { logTelemetry } from './state/telemetry';
import { getToken } from './auth/authStorage';
import { isTunnelGuest, useEditorIdentity } from './auth/identity';
import { cloudInviteSessionAtom } from './auth/inviteSession';
import { apiGet, apiPost, ApiError } from './api/client';
import { createCloudWorkflow, getCloudRun } from './api/website';
import { mapCloudRunStatus, deriveCloudNodeStatuses, buildCloudNodeStatuses } from './utils/cloudRunStatus';
import { safeValidateHostStatus } from './api/validators';
import { getLocalTemplateWorkflow } from './localTemplates';
import { authUserAtom, cloudConfigAtom, requestedWorkflowIdAtom } from './state/appAtoms';
import {
  collabRoom, collabRoomIdAtom, useCollabBackendSwitch, useCollabUnit, useCollabWanted,
} from './state/collabSession';
import { focusModeAtom } from './state/layoutAtoms';
import { batchCountAtom, hostStatusAtom, runSubmittingAtom } from './state/runAtoms';
import { openModal } from './features/modals/modalRegistry';
import { landingViewport } from './features/templates/templateLanding';
import { remapTemplateWorkflow } from './features/templates/templateIds';
import { useTemplateDeepLink } from './features/templates/templateDeepLink';
import { getMcpRuntime } from './mcp/runtime';
import { record } from './mcp/hostUtils';
import type { Workflow, WorkflowNode, TemplateInfo, HostStatus } from './types';


type Comment = NonNullable<Workflow['comments']>[number];

function workflowNameSignature(workflows: Workflow[]): string {
  return JSON.stringify(workflows.map(workflow => [workflow.id ?? '', workflow.name || 'Untitled']));
}

async function fetchTemplateWorkflow(template: TemplateInfo): Promise<Workflow | null> {
  try {
    const data = await apiGet<Workflow>(`/api/workflow_templates/${template.filename}`);
    return data ? remapTemplateWorkflow(data) : null;
  } catch {
    const data = await getLocalTemplateWorkflow(template.filename).catch(error => {
      logError('templates.local', error);
      return null;
    });
    return data ? remapTemplateWorkflow(data) : null;
  }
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
  const appFileActionCopy = useMemo(() => makeAppFileActionCopy(t), [t]);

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
  const setCloudRuntimeConfig = useSetAtom(cloudConfigAtom);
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

  // Stash the hash payload at app mount so we can replay it once
  // handleImport is wired up. We strip the hash immediately so a refresh
  // doesn't keep stomping the workspace if the import fails mid-flight.
  const pendingHashWorkflowRef = useRef<Workflow | null>(null);
  useEffect(() => {
    const wf = readWorkflowFromHash();
    if (!wf) return;
    pendingHashWorkflowRef.current = wf;
    clearShareHash();
  }, []);

  // ---------------------------------------------------------------------------
  // DOI→workflow flow (/build?doi=<identifier>). Captured at mount like the
  // hash share payload, then run once the registry + cloud config are ready.
  // ---------------------------------------------------------------------------
  const pendingDoiRef = useRef<string | null>(null);
  const [doiUploadRequest, setDoiUploadRequest] = useState<DoiUploadRequest | null>(null);
  const [doiTelemetry, setDoiTelemetry] = useState<DoiTelemetry>(EMPTY_DOI_TELEMETRY);
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const doi = params.get('doi');
    if (!doi) return;
    pendingDoiRef.current = doi;
    // Keep the DOI visible (and shareable) in the URL without re-triggering
    // the flow on refresh: doi= is the trigger, from-doi= is informational.
    params.delete('doi');
    params.set('from-doi', doi);
    const next = `${window.location.pathname}?${params}${window.location.hash}`;
    window.history.replaceState(null, '', next);
  }, []);

  // Fresh-state refs so the async flow never reads a stale closure mid-build.
  const workflowsStateRef = useRef(workflows);
  workflowsStateRef.current = workflows;
  const doiFlowStartedRef = useRef(false);
  useEffect(() => {
    const doi = pendingDoiRef.current;
    if (!doi || doiFlowStartedRef.current) return;
    if (!editorMode || !configResolved || objectInfoLoading) return;
    // The website identity arrives after /api/config. A null authUser here
    // does not mean guest: cloud restoration can still be replacing tabs.
    if (!cloudRestored) return;
    doiFlowStartedRef.current = true;
    pendingDoiRef.current = null;
    setDoiTelemetry({ ...EMPTY_DOI_TELEMETRY, startedAt: Date.now() });
    let doiTabId: string | undefined;
    let doiCloudTabId: string | undefined;
    let doiPhase = 'starting';
    const targetIndex = () => {
      if (!doiTabId) throw new Error('DOI workflow tab is unavailable');
      const index = workflowsStateRef.current.findIndex(wf => wf.id === doiTabId);
      if (index < 0) throw new Error('DOI workflow tab was closed');
      return index;
    };
    // Only a ?doi= link needs the flow, so it is loaded then, not at start.
    void import('./doi/doiFlow').then(({ runDoiFlow }) => runDoiFlow(doi, {
      objectInfo,
      // In editor mode, try the cookie-authenticated cloud endpoint even if
      // /api/me has not yet populated authUser. A genuine guest falls back.
      signedIn: Boolean(authUser) || editorMode,
      createCloudTab: async (name) => {
        doiPhase = 'creating-cloud-tab';
        try {
          const context = cloudConfig?.user?.id && cloudConfig?.team?.id ? {
            expectedUserId: cloudConfig.user.id,
            expectedTeamId: cloudConfig.team.id,
          } : null;
          if (!context) throw new Error('Cloud write identity unavailable');
          const created = await createCloudWorkflow(name, context);
          if (!created.id) throw new Error('Cloud workflow has no ID');
          doiTabId = created.id;
          doiCloudTabId = created.id;
          addCloudWorkflow(created);
        } catch (error) {
          toast.info(
            t('doiFlow.localDraftTitle'),
            { id: 'doi-local-draft', message: t('doiFlow.localDraftHint') },
          );
          throw error;
        }
      },
      addLocalTab: (name) => {
        doiPhase = 'creating-local-tab';
        doiTabId = addWorkflow({
          id: createWorkflowId(),
          version: '2.0',
          app: 'bionodulo',
          name,
          description: '',
          nodes: [],
          edges: [],
          groups: [],
          outputs: {},
          parameters: [],
        });
      },
      renameActive: (name) => {
        doiPhase = 'building';
        updateWorkflow(targetIndex(), { name });
      },
      getWorkflow: () => workflowsStateRef.current[targetIndex()],
      setWorkflow: (updater) => setWorkflow(targetIndex(), updater),
      persistWorkflow: async () => {
        doiPhase = 'saving';
        const target = workflowsStateRef.current[targetIndex()];
        if (!doiCloudTabId) return;
        if (!target || target.id !== doiCloudTabId) throw new Error('DOI workflow tab is unavailable');
        await saveCloudWorkflowNow(target);
      },
      fitView: () => {
        requestAnimationFrame(() => requestAnimationFrame(() => canvasRef.current?.fitView()));
      },
      setUploadRequest: setDoiUploadRequest,
      onProgress: (line) => {
        if (!line) {
          setDoiTelemetry(prev => ({ ...prev, active: false }));
          return;
        }
        // Keep stage lines visible while the outcome callback settles the title.
        setDoiTelemetry((prev) =>
          line
            ? { ...prev, active: true, result: 'running', lines: [...prev.lines, line] }
            : { ...prev, active: false },
        );
      },
      onAnalysisMetrics: ({ model, inputTokens, outputTokens }) => {
        setDoiTelemetry(prev => ({
          ...prev,
          model: model ?? prev.model,
          inputTokens: inputTokens ?? prev.inputTokens,
          outputTokens: outputTokens ?? prev.outputTokens,
        }));
      },
      notify: {
        loading: (title, id) => toast.loading(title, { id }),
        success: (title, id, message) => {
          setDoiTelemetry(prev => ({ ...prev, active: false, result: 'succeeded' }));
          toast.success(title, { id, message });
        },
        info: (title, id, message) => {
          setDoiTelemetry(prev => ({ ...prev, active: false, result: 'succeeded' }));
          toast.info(title, { id, message, duration: 8000 });
        },
        error: (title, id, message) => {
          setDoiTelemetry(prev => ({ ...prev, active: false, result: 'failed' }));
          toast.error(title, { id, message });
        },
        dismiss: (id) => {
          setDoiTelemetry(prev => ({ ...prev, active: false, result: 'cancelled' }));
          toast.dismiss(id);
        },
        guestBanner: () => toast.show({
          id: 'doi-guest-banner',
          tone: 'info',
          dismissible: true,
          title: t('doiFlow.guestBannerTitle'),
          message: t('doiFlow.guestBannerMessage'),
        }),
      },
      t,
    })).catch((error: unknown) => {
      const tabPresent = Boolean(doiTabId && workflowsStateRef.current.some(wf => wf.id === doiTabId));
      const reason = error instanceof Error && error.message.startsWith('DOI workflow tab')
        ? error.message : error instanceof Error ? error.name : 'UnknownError';
      logError('doi.flow', new Error(`phase=${doiPhase}; reason=${reason}; targetPresent=${tabPresent}`));
      setDoiUploadRequest(null);
      setDoiTelemetry(prev => ({ ...prev, active: false, result: 'failed' }));
      toast.error(
        t('doiFlow.interruptedTitle'),
        { id: 'doi-flow', message: t('doiFlow.interruptedHint') },
      );
    });
  }, [editorMode, configResolved, objectInfoLoading, authUser, cloudConfig, cloudRestored, objectInfo, addWorkflow, addCloudWorkflow, openCloudWorkflow, saveCloudWorkflowNow, setWorkflow, updateWorkflow, t]);

  const activeWorkflowId = activeWorkflow.id;

  // Startup URLs are navigated by useWorkflow. Only an explicit room join
  // gates collaboration; neither a URL nor room intent can rename other tabs.
  const setRequestedWorkflowId = useSetAtom(requestedWorkflowIdAtom);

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
  const canvasRef = useRef<WorkflowCanvasRef>(null);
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

  // Media paste: pasting a clipboard image / audio / generic file blob
  // (Ctrl+V outside any text input) uploads it to the workspace and spawns
  // an input_file node wired to the new path, in the middle of the view.
  useEffect(() => {
    const handler = async (event: ClipboardEvent) => {
      const target = event.target as HTMLElement | null;
      if (target) {
        const tag = target.tagName.toLowerCase();
        if (tag === 'input' || tag === 'textarea' || tag === 'select' || target.isContentEditable) return;
      }
      const items = event.clipboardData?.items;
      if (!items) return;
      const files: File[] = [];
      for (const item of Array.from(items)) {
        if (item.kind !== 'file') continue;
        const file = item.getAsFile();
        if (file) files.push(file);
      }
      if (files.length === 0) return;
      event.preventDefault();
      const meta = objectInfo.input_file;
      if (!meta) {
        toast.warning(appFileActionCopy.error.missingInputFileForPaste);
        return;
      }
      for (let i = 0; i < files.length; i += 1) {
        const file = files[i];
        const form = new FormData();
        form.append('file', file, file.name || `pasted_${Date.now()}`);
        form.append('subdir', 'uploads');
        try {
          const data = await apiPost<{ path?: string; original_name?: string; content_type?: string }>(
            '/api/workspace/upload',
            undefined,
            { body: form },
          );
          if (!data.path) throw new Error(appFileActionCopy.error.uploadResponseMissingPath);
          const newNode = createNodeFromMeta(meta, {
            select: true, title: data.original_name || meta.display_name, params: { file: data.path },
          });
          if (!addNodesToActiveWorkflow({ activeWorkflowRef, commitHistoryPatch }, [newNode])) return;
          toast.success(appFileActionCopy.toast.pastedFileAdded, {
            message: `${data.original_name || file.name} (${data.content_type || appFileActionCopy.fileTypeFallback})`,
          });
        } catch (err) {
          toast.error(appFileActionCopy.error.couldNotUploadPastedFile, { message: err instanceof Error ? err.message : String(err) });
        }
      }
    };
    window.addEventListener('paste', handler);
    return () => window.removeEventListener('paste', handler);
  }, [appFileActionCopy, commitHistoryPatch, objectInfo]);

  const cloudRuns = useCloudRunMonitor({
    editorMode, cloudConfig, cloudInviteSession, cloudLogsKey, activeWorkflow, t,
  });

  // The host opens the real cloud tabs and receives a redacted view of the
  // active graph. The conversation owns AI inference; the editor owns edits.
  const mcp = getMcpRuntime();
  const [hostRun, setHostRun] = useState<{ id: string; workflowId?: string }>();
  const monitoredHostRuns = useRef(new Set<string>());
  const handledHostOpen = useRef<unknown>(undefined);
  const hostSaveStates = useRef(cloudSaveStates);
  hostSaveStates.current = cloudSaveStates;
  useEffect(() => {
    if (!mcp || !cloudRestored) return;
    return mcp.onOpen(context => {
      if (context === handledHostOpen.current) return;
      handledHostOpen.current = context;
      void (async () => {
        if (context.team_id && context.team_id !== mcp.teamId) {
          if (Object.keys(hostSaveStates.current).length) throw new Error(t('mcpHost.saveBeforeSwitchingTeams'));
          setCloudRuntimeConfig(await mcp.selectTeam(context.team_id));
          setRequestedWorkflowId(context.workflow_id || null);
          if (context.run_id) setHostRun({ id: context.run_id, workflowId: context.workflow_id });
          return;
        }
        if (context.workflow_id && !await openCloudWorkflow(context.workflow_id)) {
          throw new Error(t('mcpHost.workflowOpenFailed'));
        }
        if (context.run_id) setHostRun({ id: context.run_id, workflowId: context.workflow_id });
      })().catch(error => toast.error(t('mcpHost.openRequestFailed'), { message: error instanceof Error ? error.message : String(error) }));
    });
  }, [mcp, cloudRestored, openCloudWorkflow, setCloudRuntimeConfig, setRequestedWorkflowId, t]);
  useEffect(() => {
    if (!mcp) return;
    const timer = window.setTimeout(() => {
      // The masking rule loads on first use: only an MCP host page needs it.
      void import('./mcp/context').then(({ contextDraft }) => mcp.host.context(record(contextDraft({
        workflow: activeWorkflow, team_id: mcp.teamId, run_id: hostRun?.id,
        save_pending: Boolean(cloudSaveStates[activeWorkflow.id || '']),
      })))).catch(error => {
        logError('mcp.context', error);
      });
    }, 350);
    return () => window.clearTimeout(timer);
  }, [mcp, activeWorkflow, hostRun?.id, cloudSaveStates]);
  useEffect(() => {
    if (!hostRun || (hostRun.workflowId && activeWorkflow.id !== hostRun.workflowId) || monitoredHostRuns.current.has(hostRun.id)) return;
    monitoredHostRuns.current.add(hostRun.id);
    const notFound = () => { monitoredHostRuns.current.delete(hostRun.id); toast.error(t('mcpHost.cloudRunLoadFailed')); };
    void getCloudRun(hostRun.id).then(snapshot => {
      if (!snapshot) { notFound(); return; }
      if (snapshot.workflowId && snapshot.workflowId !== activeWorkflow.id) {
        monitoredHostRuns.current.delete(hostRun.id);
        void openCloudWorkflow(snapshot.workflowId).then(opened => {
          if (!opened) throw new Error(t('mcpHost.workflowOpenFailed'));
          setHostRun({ id: hostRun.id, workflowId: snapshot.workflowId! });
        })
          .catch(error => toast.error(t('mcpHost.runWorkflowOpenFailed'), { message: String(error) }));
        return;
      }
      const immutableContext = snapshot.workflowContext ?? null;
      const observed = deriveCloudNodeStatuses(snapshot.logs || '');
      const executionPlan = immutableContext?.executionNodeIds ?? [...observed.keys()];
      const workflowName = immutableContext?.workflowName || '';
      addRun({ run_id: hostRun.id, status: mapCloudRunStatus(snapshot.status),
        workflow_id: snapshot.workflowId || hostRun.workflowId,
        workflow_name: workflowName, start_time: snapshot.createdAt || new Date().toISOString(),
        execution_plan: executionPlan, cloud_workflow_context: immutableContext,
        node_statuses: buildCloudNodeStatuses(executionPlan, observed, mapCloudRunStatus(snapshot.status),
          snapshot.errorMessage, immutableContext?.executionNodeIds != null),
        node_outputs: {}, previews: {}, artifacts: {}, options: { cloud: true },
      });
      // The host asked to see this run, so it is shown whatever its state.
      setRunsDrawerOpen(true);
      cloudRuns.poll(hostRun.id, { workflow_id: snapshot.workflowId || hostRun.workflowId, workflow_name: workflowName });
    }, error => {
      logError('mcp.hostRun', error);
      notFound();
    });
  }, [hostRun, activeWorkflow, cloudRuns, openCloudWorkflow, t]);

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

  const confirmTemplateReplace = useConfirmTemplateReplace({
    collabSession: collabSessionActive,
    hostedEditor: editorMode,
    workflowRef: activeWorkflowRef,
  });
  // Resolves false when the user keeps the open workflow, so the gallery stays open.
  // From the gallery, a template replaces the open workflow in a shared session
  // and in the hosted editor (after asking), and opens a new tab elsewhere. A
  // link is followed without the person having chosen the open tab: it fills
  // that tab only when the tab is blank and untouched, and otherwise opens a
  // new tab (in the hosted editor a new cloud workflow), so it never overwrites
  // anything and needs no question. A blank tab whose room someone else is in
  // is not filled either.
  const handleLoadTemplate = useCallback(async (template: TemplateInfo, source: 'gallery' | 'link' = 'gallery'): Promise<boolean> => {
    const intoOpenTab = source === 'link'
      ? templateLinkFillsOpenTab(
        activeWorkflowRef.current,
        dirtyIdsRef.current.has(activeWorkflowRef.current.id),
        collabSessionActive && Boolean(collabRoom.current?.othersPresent()),
      )
      : collabSessionActive || editorMode;
    if (source === 'gallery' && !await confirmTemplateReplace(template)) return false;
    logTelemetry('template.load', { id: template.id, name: template.name, category: template.category });
    const wf = await fetchTemplateWorkflow(template);
    if (!wf || browserStorageScopeRef.current !== browserStorageOwnership) {
      return true;
    }
    // A link is followed once the template has arrived: the blank tab it was
    // to fill may have been typed into, or left, meanwhile, and then the
    // template opens in a tab of its own instead.
    const targetId = activeWorkflowId;
    const fillsTab = intoOpenTab && (source !== 'link' || (activeWorkflowRef.current.id === targetId && templateLinkFillsOpenTab(
      activeWorkflowRef.current,
      dirtyIdsRef.current.has(targetId),
      collabSessionActive && Boolean(collabRoom.current?.othersPresent()),
    )));
    let openedId = targetId;
    const targetIndex = workflowsStateRef.current.findIndex(open => open.id === targetId);
    if (fillsTab && targetIndex >= 0) {
      // Keep the SAME workflow id and replace its content. Collab needs this so
      // a shared room stays on one id; the cloud editor needs it so the template
      // persists to the workflow row the tab already has.
      const sharedWorkflow = withWorkflowId(wf, targetId);
      // Opening a template is no edit: a queue mode runs it after the person's own edits only.
      queueContentOpened(targetId);
      // What the tab held is one Undo away.
      workflowDocuments.contentReplaced(targetId);
      // Replace the tab's document instead of shallow-merging it. A template
      // without parameters must not inherit runtime parameters from the
      // workflow that was open before it.
      setWorkflow(targetIndex, () => sharedWorkflow);
      if (collabSessionActive) collabRoom.current?.replaceWorkflow(sharedWorkflow);
    } else {
      openedId = addWorkflow(wf);
    }
    rememberRecentWorkflow({
      id: openedId,
      name: wf.name || template.name || t('common.untitled'),
      source: 'template',
      filename: template.filename,
      thumbnailUrl: (template as { thumbnail_url?: string }).thumbnail_url || renderRecentThumbnail(wf),
      nodeCount: wf.nodes?.length ?? 0,
    }, browserStorageScope);
    // A template opens on its note at a readable zoom, not on the whole graph.
    canvasRef.current?.frameWorkflow(openedId, landingViewport);
    // Resolve is auto-triggered by the activeWorkflow useEffect
    return true;
  }, [activeWorkflowId, addWorkflow, collabSessionActive, confirmTemplateReplace, editorMode, setWorkflow, t, browserStorageScope, browserStorageOwnership]);

  // ?template=<id> opens that template the way the gallery would, once the
  // open tabs are restored.
  const handleLoadTemplateLink = useCallback((template: TemplateInfo) => handleLoadTemplate(template, 'link'), [handleLoadTemplate]);
  useTemplateDeepLink(settingsReady && configResolved && (!editorMode || cloudRestored), handleLoadTemplateLink);

  // Getting started lists recent workflows: a template loads into a tab, a
  // shared workflow is joined when collaboration is on.
  const openRecentFromGettingStarted = useCallback(async (entry: RecentWorkflow) => {
    if (entry.source === 'template' && entry.filename) {
      const template = {
        id: entry.id,
        name: entry.name,
        filename: entry.filename,
        description: '',
        node_count: entry.nodeCount ?? 0,
      } as TemplateInfo;
      await handleLoadTemplate(template);
      return;
    }
    // A workflow opened before is shown when its tab is open. Asking for it as
    // the room to wait for would close the session's room until a tab of that
    // id came on screen.
    const index = workflowsStateRef.current.findIndex(open => open.id === entry.id);
    if (index >= 0) setActiveIndex(index);
  }, [handleLoadTemplate, setActiveIndex]);

  const handleImport = useCallback((wf: Workflow) => {
    if (browserStorageScopeRef.current !== browserStorageOwnership) return;
    logTelemetry('workflow.import', { name: wf.name, nodes: wf.nodes?.length ?? 0 });
    // A collaboration session replaces the shared tab's content; otherwise the
    // import opens in a tab of its own, with an id addWorkflow keeps distinct.
    let openedId = activeWorkflowId;
    if (collabSessionActive) {
      const sharedWorkflow = withWorkflowId(wf, activeWorkflowId);
      updateWorkflow(activeIndex, sharedWorkflow);
      collabRoom.current?.replaceWorkflow(sharedWorkflow);
    } else {
      openedId = addWorkflow(wf, { distinctName: true });
    }
    rememberRecentWorkflow({
      id: openedId,
      name: wf.name || t('workflowImport.importedFallbackName'),
      source: 'import',
      thumbnailUrl: renderRecentThumbnail(wf),
      nodeCount: wf.nodes?.length ?? 0,
    }, browserStorageScope);
    canvasRef.current?.frameWorkflow(openedId);
    // Resolve is auto-triggered by the activeWorkflow useEffect
  }, [activeIndex, activeWorkflowId, addWorkflow, collabSessionActive, t, updateWorkflow, browserStorageScope, browserStorageOwnership]);

  // Replay any URL-hash workflow that mount stashed before handleImport
  // existed. Runs once handleImport stabilises.
  useEffect(() => {
    const pending = pendingHashWorkflowRef.current;
    if (!pending) return;
    pendingHashWorkflowRef.current = null;
    handleImport(pending);
    toast.success(t('workflowImport.loadedFromUrl'), { message: pending.name || t('workflowImport.untitledLower') });
  }, [handleImport, t]);

  const handleApplyWorkflow = useCallback((wf: Workflow) => {
    const sharedWorkflow = withWorkflowId(wf, activeWorkflowId);
    // The assistant made it: a queue mode does not run it before the person presses Run.
    noteForeignContent(workflowsStateRef.current[activeIndex], sharedWorkflow);
    // One undo step, also on a tab with no edit yet: Ctrl+Z brings back what
    // the tab showed, and in a room or a cloud tab that goes out like any edit.
    workflowDocuments.contentReplaced(activeWorkflowId);
    setWorkflow(activeIndex, () => sharedWorkflow);
    if (collabSessionActive) collabRoom.current?.replaceWorkflow(sharedWorkflow);
  }, [activeIndex, activeWorkflowId, collabSessionActive, setWorkflow]);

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
    addNode: meta => createAddNodeFromPalette({ meta, activeWorkflowRef, isCurrentHistory, commitHistoryPatch })(),
    nodeCatalog: () => objectInfo,
    recentWorkflows: () => getRecentWorkflows(browserStorageScope),
    openRecentWorkflow: async entry => {
      if (browserStorageScopeRef.current !== browserStorageOwnership) return;
      if (entry.filename) {
        const template = { id: entry.id, name: entry.name, filename: entry.filename, category: '', tags: [], tools: [], description: '', node_count: 0 } as TemplateInfo;
        await handleLoadTemplate(template);
      }
    },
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

  useWorkflowSnapshot({ workflow: activeWorkflow, storageScope: browserStorageScope });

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
      addNodesToActiveWorkflow({ activeWorkflowRef, commitHistoryPatch }, [createNodeFromMeta(meta, { select: true })]);
    },
    addGeneratedNode: async nodeId => {
      const meta = await registerNode(nodeId);
      addNodesToActiveWorkflow({ activeWorkflowRef, commitHistoryPatch }, [createNodeFromMeta(meta, { select: true })]);
    },
    workflow: activeWorkflow,
    loadTemplate: handleLoadTemplate,
    importWorkflow: handleImport,
    selectResumeCheckpoint: setResumeCheckpoint,
    clerkAuth: clerk,
  };

  return (
    <EditorShell
      overlays={(
        <>
          {editorMode && <CloudLogPersistence storageKey={cloudLogsKey} />}
          {doiUploadRequest && <DoiUploadOverlay request={doiUploadRequest} />}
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
        onHostFullscreen: mcp?.host.canFullscreen?.() ? () => { void mcp.host.fullscreen?.().catch(error => toast.error(t('mcpHost.fullScreenFailed'), { message: String(error) })); } : undefined,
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
      onCanvasDragOver={(e) => {
        const types = e.dataTransfer.types;
        if (
          types.includes('application/bionodulo-workflow-path')
          || types.includes('application/bionodulo-workspace-file')
          || types.includes(NODE_DRAG_TYPE)
        ) {
          e.preventDefault();
          e.dataTransfer.dropEffect = 'copy';
        }
      }}
      onCanvasDrop={createWorkspaceFileDrop({
        objectInfo, canvasRef, activeWorkflowRef, commitHistoryPatch, appFileActionCopy, handleImport,
      })}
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
      statusIsland={{ workflow: activeWorkflow, systemStats: hostFeaturesEnabled, doi: doiTelemetry }}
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
        importWorkflow: handleImport,
        applyWorkflow: handleApplyWorkflow,
        markExported: markSaved,
        submitBatch: handleBatchSheetSubmit,
        focusNode: nodeId => { void locateNode({ nodeId }); },
        openRecent: openRecentFromGettingStarted,
        openCloudWorkflow: id => { void openCloudWorkflow(id); },
        newCloudWorkflow: () => { void newCloudWorkflow(); },
        closedTabScope: browserStorageScope,
        reopenClosedTab: key => { void reopenClosedTab(key); },
      }}
    />
  );
}
