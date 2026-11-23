import { runDoiFlow, type DoiUploadRequest } from './doi/doiFlow';
import { DoiUploadOverlay } from './doi/DoiUploadOverlay';
import { EMPTY_DOI_TELEMETRY, type DoiTelemetry } from './components/layout/status-island/DoiTelemetryPanel';
import { useState, useCallback, useEffect, useLayoutEffect, useRef, useMemo } from 'react';
import { getDefaultStore, useAtom, useAtomValue, useSetAtom } from 'jotai';
import { useTranslation } from 'react-i18next';
import EditorShell from './components/layout/EditorShell';
import ErrorBoundary from './components/layout/ErrorBoundary';
import WorkflowCanvas, { type WorkflowCanvasRef } from './components/canvas/WorkflowCanvas';

import { templateLinkFillsOpenTab, useConfirmTemplateReplace } from './components/panels/templateReplace';
import { cloudLogStorageKey } from './hooks/cloud/useCloudLogStorage';

// Cloud editor live collaboration (Yjs over the Cloudflare Durable-Objects
// Worker). When set, collab "rooms" are implicit (team + workflow) — there is no
// local FastAPI room/share backend to call.
const CLOUD_COLLAB = !getMcpRuntime() && (import.meta.env.VITE_COLLAB_PROVIDER || '').trim() === 'durable-objects';

import type { SampleSheetRun } from './components/modals/BatchSampleSheetModal';
import { confirmDialog, promptDialog, toast } from './components/ui';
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
import { useAuth, useCollabPolling, useDeepLinkJoin } from './hooks/collab';
import { useCollabRoomTarget } from './hooks/collab/useCollabRoomTarget';
import { useCollabDocSync } from './hooks/collab/useCollabDocSync';
import { useCloudConfig, useClerkAuth } from './hooks/cloud';
import { usePaletteTheme } from './hooks/usePaletteTheme';
import { logError } from './state/logging';
import { bootProgress, bootDone } from './state/bootLoader';
import { getRecentWorkflows, rememberRecentWorkflow, type RecentWorkflow } from './state/recentWorkflows';
import { resolveBrowserStorageScope } from './utils/browserStorageScope';
import { renderRecentThumbnail } from './utils/workflowThumbnail';
import { duplicateWorkflow } from './utils/duplicateWorkflow';
import { readWorkflowFromHash, clearShareHash } from './utils/workflowShare';
import { makeConsoleActionCopy } from './utils/consoleActionCopy';
import { makeAppFileActionCopy } from './utils/appFileActionCopy';
import { createWorkflowId, withWorkflowId } from './utils/workflowId';
import { useOwnRunStorage } from './features/runs/runOwnership';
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
import { useRunQueueBootstrap } from './features/runs/useRunQueueBootstrap';
import { useCloudCredits } from './features/cloudRuns/useCloudCredits';
import { useCloudRunMonitor } from './features/cloudRuns/useCloudRunMonitor';
import { createAddNodeFromPalette } from './features/canvasInput/addNodeFromPalette';
import { addNodesToActiveWorkflow, createNodeFromMeta } from './features/canvasInput/createNode';
import { NODE_DRAG_TYPE } from './features/canvasInput/nodeDrag';
import { createWorkspaceFileDrop } from './features/canvasInput/workspaceFileDrop';
import { workflowDocuments } from './features/workflow/documents';
import { normalizeWorkflow } from './features/workflow/openWorkflow';
import { createNewWorkflowTab } from './features/workflow/newWorkflowTab';
import { useWorkflowSnapshot } from './features/workflow/useWorkflowSnapshot';
import {
  toggleAIDrawer,
  openNodeSearch,
  openPanel,
  setRunsDrawerOpen,
  showConsole,
  toggleComments,
  toggleConsole,
  toggleFocusMode,
  togglePanel,
  toggleRunsDrawer,
} from './features/layout/layoutActions';
import type { PanelHostContext } from './features/panels/panelRegistry';
import { makeAppCollabCopy } from './collab/appCollabCopy';
import { appWebSocketUrl } from './utils/appBase';
import { closeEvents, connectEvents } from './api/events';
import { setLogs } from './state/logs';
import { nodeNamingKey, nodeNamingsOf } from './utils/runDisplay';
import { addRun, canvasRunScopeAtom, getRuns, latestRunAtom, setRuns, updateRun } from './state/runs';
import { runFeedback } from './features/runFeedback/runFeedback';
import { logTelemetry } from './state/telemetry';
import {
  buildCollabRoomUrl,
  buildCloudLandingUrl,
  CLOUD_HOST,
  clearCollabLinkParams,
  parseCollabLinkTarget,
  readCollabLinkTarget,
  type CollabLinkTarget,
} from './collab/shareLinks';
import {
  cloudInviteSessionAtom,
  createCloudInvite,
  joinCloudInvite,
  storedGuestName,
} from './collab/cloudInvite';
import {
  WorkflowYjsBridge, useCollab, workflowToDoc,
  CollabBadge,
  getUserColor, getToken, clearToken, AuthDialog,
} from './collab';
import { collabErrorMessage, recoverAndReprompt } from './collab/collabAuthRecovery';
import { setCollabRemoteBase } from './collab/remoteBase';
import { resolveTunnelBase } from './collab/tunnelBase';
import { valuesFromUnknownRecord } from './utils';
import { apiGet, apiPost, ApiError } from './api/client';
import { createCloudWorkflow, getCloudRun } from './api/website';
import { mapCloudRunStatus, deriveCloudNodeStatuses, buildCloudNodeStatuses } from './utils/cloudRunStatus';
import InviteDialog from './collab/InviteDialog';
import { safeValidateHostStatus } from './api/validators';
import { getLocalTemplateWorkflow } from './localTemplates';
import { authUserAtom, cloudConfigAtom, cloudAccountAtom } from './state/appAtoms';
import { showShareDialogAtom, showInviteDialogAtom } from './state/uiAtoms';
import { focusModeAtom } from './state/layoutAtoms';
import { batchCountAtom, hostStatusAtom, runSubmittingAtom } from './state/runAtoms';
import { openModal } from './features/modals/modalRegistry';
import { landingViewport } from './features/templates/templateLanding';
import { useTemplateDeepLink } from './features/templates/templateDeepLink';
import { getMcpRuntime } from './mcp/runtime';
import { contextDraft } from './mcp/context';
import { record } from './mcp/host';
import type { Workflow, WorkflowNode, TemplateInfo, HostStatus } from './types';
import type { Comment, LivePresenceUser } from './collab';

function workflowNameSignature(workflows: Workflow[]): string {
  return JSON.stringify(workflows.map(workflow => [workflow.id ?? '', workflow.name || 'Untitled']));
}

function nodeTypeSignature(nodes: WorkflowNode[]): string {
  return JSON.stringify(nodes.map(node => [node.id, node.type]));
}

function emptySharedWorkflow(id: string, name: string): Workflow {
  return {
    id,
    version: '2.0',
    app: 'bionodulo',
    name,
    description: '',
    nodes: [],
    edges: [],
    groups: [],
    outputs: {},
  };
}

function workflowFromCollabSnapshot(workflowId: string, snapshot: Record<string, unknown>, fallbackName: string): Workflow {
  const meta = (snapshot.meta && typeof snapshot.meta === 'object' ? snapshot.meta : {}) as Record<string, unknown>;
  return {
    id: workflowId,
    version: String(meta.version || '2.0'),
    app: 'bionodulo',
    name: String(meta.name || fallbackName),
    description: '',
    nodes: valuesFromUnknownRecord<WorkflowNode>(snapshot.nodes),
    edges: valuesFromUnknownRecord<Workflow['edges'][number]>(snapshot.edges),
    groups: valuesFromUnknownRecord<Workflow['groups'][number]>(snapshot.groups),
    outputs: {},
  };
}

function remapTemplateWorkflow(data: Workflow): Workflow {
  const oldToNew = new Map<string, string>();
  data.nodes = data.nodes.map((n, i) => {
    const newId = `${n.type}_${Date.now()}_${i}`;
    oldToNew.set(n.id, newId);
    return { ...n, id: newId };
  });
  data.edges = data.edges.map(e => ({
    ...e,
    from: { ...e.from, node: oldToNew.get(e.from.node) || e.from.node },
    to: { ...e.to, node: oldToNew.get(e.to.node) || e.to.node },
  }));
  data.outputs = Object.fromEntries(
    Object.entries(data.outputs || {}).map(([name, nodeId]) => [
      name,
      oldToNew.get(nodeId) || nodeId,
    ]),
  );
  return data;
}

async function fetchTemplateWorkflow(template: TemplateInfo): Promise<Workflow | null> {
  try {
    const data = await apiGet<Workflow>(`/api/workflow_templates/${template.filename}`);
    return data ? remapTemplateWorkflow(data) : null;
  } catch {
    const data = getLocalTemplateWorkflow(template.filename);
    return data ? remapTemplateWorkflow(data) : null;
  }
}

export default function App() {
  const { t } = useTranslation();
  const settingsReady = useSettingsReady();
  const {
    workflows, activeIndex, activeWorkflow, dirtyIds, markSaved, validation, resolveReport,
    setWorkflow, updateWorkflow, updateWorkflowFromRoom, addTab, addWorkflow, addCloudWorkflow, closeTabs, reorderWorkflows, setActiveIndex,
    openCloudWorkflow, newCloudWorkflow, saveCloudWorkflowNow, setSharedWorkflow,
    cloudSaveStates,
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
  const appCollabCopy = useMemo(() => makeAppCollabCopy(t), [t]);

  // Authentication state — extracted to useAuth.
  const [collabSetting] = useSetting('bionodulo.collab.enabled');
  const collabEnabled = !getMcpRuntime() && collabSetting;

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
  const initialCollabTarget = useMemo(() => readCollabLinkTarget(), []);
  const [collabInvite, setCollabInvite] = useState<CollabLinkTarget | null>(initialCollabTarget);
  const [collabPublicBaseUrl, setCollabPublicBaseUrl] = useState<string | null>(null);
  const [collabRoomActive, setCollabRoomActive] = useState(false);
  const [pendingCollabAction, setPendingCollabAction] = useState<
    { type: 'create' } | { type: 'join'; target: CollabLinkTarget } | null
  >(null);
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
  // Host-only features run only in a resolved, non-editor config.
  const hostFeaturesEnabled = configResolved && !editorMode;
  // Optional Clerk sign-in for self-host when a publishable key is configured
  // and we are not in cloud auto-login mode. No-op otherwise.
  const clerk = useClerkAuth(syncClerkIdentity);
  const {
    authUser,
    authReady,
    showAuthDialog,
    setShowAuthDialog,
    handleAuthLogin,
    handleAuthClose,
    // Editor mode is also an auto-login context: identity comes from the website
    // session (seeded into authUser via /api/me), so treat it like cloudMode for
    // auth — mark ready, never show the guest dialog, never null authUser.
  } = useAuth({ collabEnabled, settingsReady, cloudMode: cloudMode || editorMode });
  const setAuthUser = useSetAtom(authUserAtom);
  const setShowShareDialog = useSetAtom(showShareDialogAtom);
  const setShowInviteDialog = useSetAtom(showInviteDialogAtom);
  const resetCollabOnStartupRef = useRef(false);

  useEffect(() => {
    if (!settingsReady || resetCollabOnStartupRef.current) return;
    resetCollabOnStartupRef.current = true;
    if (getSetting('bionodulo.collab.enabled')) {
      setSetting('bionodulo.collab.enabled', false);
    }
  }, [settingsReady]);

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
    void runDoiFlow(doi, {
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
    }).catch((error: unknown) => {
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
  const { requestedWorkflowId, setRequestedWorkflowId, requestedWorkflowPending } = useCollabRoomTarget(activeWorkflowId);

  const cloudInviteSession = useAtomValue(cloudInviteSessionAtom);
  const browserStorageScope = useMemo(() => resolveBrowserStorageScope(
    cloudConfig, Boolean(cloudInviteSession && !cloudInviteSession.member),
  ), [cloudConfig, cloudInviteSession]);
  const browserStorageOwnership = useOwnershipEpoch(browserStorageScope.identity, authUser?.id ?? null,
    cloudInviteSession && !cloudInviteSession.member ? cloudInviteSession : null);
  const browserStorageScopeRef = useRef(browserStorageOwnership);
  browserStorageScopeRef.current = browserStorageOwnership;
  useOwnRunStorage(browserStorageScope.storageSuffix);
  const setCloudInviteSessionAtom = useSetAtom(cloudInviteSessionAtom);
  const guestSessionForWorkflow = (
    cloudInviteSession
    && cloudInviteSession.workflowId === activeWorkflowId
  ) ? cloudInviteSession : null;
  const collabViewerReadOnly = Boolean(
    guestSessionForWorkflow && !guestSessionForWorkflow.member && guestSessionForWorkflow.role === 'viewer'
  );

  // Collaboration setup
    const currentUser = useMemo(() => {
    if (guestSessionForWorkflow) {
      return {
        id: `guest:${guestSessionForWorkflow.name}`,
        name: guestSessionForWorkflow.name,
        color: getUserColor(`guest:${guestSessionForWorkflow.name}`),
      };
    }
    if (authUser) {
      return { id: authUser.id, name: authUser.name, color: getUserColor('anonymous') };
    }
    return { id: 'anonymous', name: appCollabCopy.anonymousUserName, color: getUserColor('anonymous') };
  }, [appCollabCopy.anonymousUserName, authUser?.color, authUser?.id, authUser?.name, guestSessionForWorkflow?.name]);

  // Share-link guest session (cloud): carries identity + room access, so it
  // stands in for authUser in the collab gate below.
  const collabWorkflowId = (
    collabEnabled
    && collabRoomActive
    && settingsReady
    && authReady
    && (Boolean(authUser) || Boolean(guestSessionForWorkflow))
    && !requestedWorkflowPending
  ) ? activeWorkflowId : null;
  const collabSessionActive = Boolean(collabWorkflowId);

  const {
    doc: collabDoc,
    localSessionId: collabSessionId,
    connected: collabConnected,
    connecting: collabConnecting,
    activeUsers: collabActiveUsers,
    setCursor: setCollabCursor,
    setSelection: setCollabSelection,
    error: collabError,
    reconnectAttempt: collabReconnectAttempt,
    offline: collabOffline,
  } = useCollab(collabWorkflowId, currentUser);

  // Everyone in a live cloud session saves the same merged workflow to one
  // row, so a save of theirs is not a conflict for the others. That holds only
  // while the room is connected and someone else is in it: a tab alone in its
  // room is checked like any other.
  const liveRoomWorkflowId = editorMode && collabConnected && collabActiveUsers.length > 0 ? collabWorkflowId : null;
  useEffect(() => {
    setSharedWorkflow(liveRoomWorkflowId);
  }, [setSharedWorkflow, liveRoomWorkflowId]);

  const bridgeRef = useRef<WorkflowYjsBridge | null>(null);
  const suppressLocalSeedForWorkflowRef = useRef<string | null>(null);
  const activeWorkflowRef = useRef(activeWorkflow);
  const updateWorkflowRef = useRef(updateWorkflowFromRoom);
  const dirtyIdsRef = useRef(dirtyIds);

  useEffect(() => { activeWorkflowRef.current = activeWorkflow; }, [activeWorkflow]);
  useEffect(() => { dirtyIdsRef.current = dirtyIds; }, [dirtyIds]);
  useEffect(() => { updateWorkflowRef.current = updateWorkflowFromRoom; }, [updateWorkflowFromRoom]);

  // A shared workflow that fills an empty tab is framed once its nodes are
  // measured; the canvas leaves an empty tab at 100 % and never fits on a
  // local first node.
  const frameRemoteFill = useCallback(() => {
    canvasRef.current?.frameWorkflow(activeWorkflowRef.current.id);
  }, []);
  useCollabDocSync({
    doc: collabDoc,
    connecting: collabConnecting,
    workflowId: activeWorkflowId,
    tabIndex: activeIndex,
    workflowRef: activeWorkflowRef,
    updateWorkflowRef,
    suppressLocalSeedForWorkflowRef,
    bridgeRef,
    onRemoteFill: frameRemoteFill,
  });

  const [followingUserId, setFollowingUserId] = useState<string | null>(null);
  const [livePresenceUsers, setLivePresenceUsers] = useState<LivePresenceUser[]>([]);

  // Comments are part of the workflow (persisted with it) and sync in real time
  // through the collab Yjs doc when a session is active (bridge wiring below).
  const workflowComments = useMemo<Comment[]>(() => activeWorkflow.comments ?? [], [activeWorkflow.comments]);

  const applyComments = useCallback((next: Comment[]) => {
    updateWorkflow(activeIndex, { comments: next });
    bridgeRef.current?.onCommentsChanged(next);
  }, [activeIndex, updateWorkflow]);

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

  useCollabPolling({ collabEnabled: collabSessionActive, setLivePresenceUsers });

  useEffect(() => {
    if (!followingUserId) return;
    const user = collabActiveUsers.find(candidate => (
      candidate.user.sessionId === followingUserId || candidate.user.id === followingUserId
    ));
    if (user?.viewport) {
      canvasRef.current?.setViewport(user.viewport);
    }
  }, [collabActiveUsers, followingUserId]);

  const publishCollabWorkflowSnapshot = useCallback(async (workflow: Workflow) => {
    if (!collabSessionActive || !workflow.id) return;
    const token = getToken();
    if (!token) return;
    try {
      await apiPost(`/api/collab/workflows/${encodeURIComponent(workflow.id)}/snapshot`, { workflow });
    } catch (err) {
      logError('collab.snapshot.publish', err);
      // The socket bridge still handles normal collaboration when REST is unavailable.
    }
  }, [collabSessionActive]);

  const fetchCollabSnapshot = useCallback(async (workflowId: string, fallbackName: string): Promise<Workflow | null> => {
    const token = getToken();
    if (!token) return null;
    let data: { snapshot?: Record<string, unknown> };
    try {
      data = await apiGet<{ snapshot?: Record<string, unknown> }>(
        `/api/collab/workflows/${encodeURIComponent(workflowId)}/snapshot`,
      );
    } catch {
      return null;
    }
    if (!data.snapshot) return null;
    return workflowFromCollabSnapshot(workflowId, data.snapshot, fallbackName);
  }, []);

  const activeInviteToken = collabInvite?.workflowId === activeWorkflowId
    ? collabInvite.inviteToken ?? null
    : null;
  const activeCollabJoinTarget = collabInvite?.workflowId === activeWorkflowId ? collabInvite : undefined;
  const collabShareLink = useMemo(
    () => buildCollabRoomUrl(activeWorkflowId, activeInviteToken, collabPublicBaseUrl),
    [activeWorkflowId, activeInviteToken, collabPublicBaseUrl],
  );
  const hasPendingJoinLink = Boolean(
    requestedWorkflowId
    && !collabEnabled
    && activeWorkflowId === requestedWorkflowId,
  );

  const requestCollabAuth = useCallback((action: { type: 'create' } | { type: 'join'; target: CollabLinkTarget }) => {
    setSetting('bionodulo.collab.enabled', true);
    setPendingCollabAction(action);
    setShowAuthDialog(true);
  }, [setShowAuthDialog]);

  const handleCreateCollabSession = useCallback(async () => {
    if (!authUser) {
      requestCollabAuth({ type: 'create' });
      return;
    }
    // Cloud editor: the "room" is the team's workflow. Collaboration on
    // connects to the shared doc; teammates open the same workflow, and a
    // SHARE LINK (workflow_invites on the website) lets ANYONE with the link
    // join as guest — auto-joined, name-or-login, edit/run per the invite role.
    if (CLOUD_COLLAB) {
      setSetting('bionodulo.collab.enabled', true);
      setCollabRoomActive(true);
      try {
        const { link } = await createCloudInvite(activeWorkflowId, 'editor');
        setCloudShareLink(link);
        navigator.clipboard?.writeText(link).catch(() => undefined);
        toast.success(appCollabCopy.toast.linkReady, {
          message: appCollabCopy.cloudShareLinkCopied(),
        });
      } catch (err) {
        // Link creation is a bonus, not a gate — collab still works for the team.
        logError('collab.invite.create', err);
        toast.info(appCollabCopy.toast.linkReady, {
          message: appCollabCopy.cloudCollabOn(),
        });
      }
      setShowInviteDialog(true);
      return;
    }
    setSetting('bionodulo.collab.enabled', true);
    try {
      const room = await apiPost<{
        workflow_id: string;
        invite_token: string;
        role: string;
        public_url?: string | null;
      }>('/api/collab/rooms', { workflow_id: activeWorkflowId, role: 'editor' });
      const tunnelBase = await resolveTunnelBase(room.public_url);
      setCollabPublicBaseUrl(tunnelBase);
      setCollabInvite({ workflowId: room.workflow_id, inviteToken: room.invite_token });
      await apiPost(`/api/collab/workflows/${encodeURIComponent(room.workflow_id)}/snapshot`, {
        workflow: activeWorkflow,
      });
      setCollabRoomActive(true);
      const url = tunnelBase
        ? buildCloudLandingUrl({ cloudHost: CLOUD_HOST, tunnelBase, workflowId: room.workflow_id, inviteToken: room.invite_token })
        : buildCollabRoomUrl(room.workflow_id, room.invite_token);
      try {
        if (!navigator.clipboard) throw new Error('Clipboard unavailable');
        await navigator.clipboard.writeText(url);
        toast.success(appCollabCopy.toast.linkCopied, {
          message: appCollabCopy.createLinkCopiedMessage(Boolean(tunnelBase)),
        });
      } catch {
        toast.success(appCollabCopy.toast.linkReady, {
          message: appCollabCopy.createLinkReadyMessage(Boolean(tunnelBase)),
        });
      }
      setShowShareDialog(true);
    } catch (err) {
      if (recoverAndReprompt(err, { clearToken, setAuthUser: (u) => setAuthUser(u), requestCollabAuth, action: { type: 'create' } })) {
        setSetting('bionodulo.collab.enabled', false);
        return;
      }
      setSetting('bionodulo.collab.enabled', false);
      setCollabRoomActive(false);
      toast.error(appCollabCopy.error.createLinkFailed, { message: err instanceof Error ? err.message : String(err) });
      logError('collab.room.create', err);
    }
  }, [
    activeWorkflow,
    activeWorkflow.id,
    activeWorkflowId,
    appCollabCopy,
    authUser,
    collabSessionActive,
    setCollabRoomActive,
    requestCollabAuth,
    setAuthUser,
    setShowShareDialog,
    setShowInviteDialog,
    t,
  ]);

  const handleJoinCollabSession = useCallback(async (target?: CollabLinkTarget) => {
    let joinTarget = target;
    if (!joinTarget) {
      const value = await promptDialog(appCollabCopy.joinPrompt());
      if (!value) return;
      joinTarget = parseCollabLinkTarget(value) ?? undefined;
    }
    if (!joinTarget) {
      toast.error(appCollabCopy.error.invalidLinkTitle, { message: appCollabCopy.error.invalidLinkMessage });
      return;
    }
    setRequestedWorkflowId(joinTarget.workflowId);
    if (!CLOUD_COLLAB && activeWorkflow.id !== joinTarget.workflowId) {
      updateWorkflow(activeIndex, { id: joinTarget.workflowId });
    }
    if (!authUser) {
      requestCollabAuth({ type: 'join', target: joinTarget });
      return;
    }
    // Cloud editor: joining == opening the team's workflow; the room token is
    // fetched on connect. No local FastAPI join call.
    if (CLOUD_COLLAB) {
      if (!await openCloudWorkflow(joinTarget.workflowId)) {
        toast.error(appCollabCopy.error.joinFailed);
        return;
      }
      setSetting('bionodulo.collab.enabled', true);
      setCollabRoomActive(true);
      toast.success(appCollabCopy.toast.joined, { message: appCollabCopy.cloudCollabOn() });
      return;
    }
    setSetting('bionodulo.collab.enabled', true);
    try {
      const joined = await apiPost<{ workflow_id: string; role: string }>('/api/collab/rooms/join', {
        workflow_id: joinTarget.workflowId,
        invite_token: joinTarget.inviteToken || null,
      });
      setCollabInvite(joinTarget.inviteToken ? joinTarget : null);
      setCollabRoomActive(true);
      toast.success(appCollabCopy.toast.joined, { message: appCollabCopy.connectedAsRole(joined.role) });
    } catch (err) {
      if (recoverAndReprompt(err, { clearToken, setAuthUser: (u) => setAuthUser(u), requestCollabAuth, action: { type: 'join', target: joinTarget! } })) {
        setSetting('bionodulo.collab.enabled', false);
        return;
      }
      setSetting('bionodulo.collab.enabled', false);
      setCollabRoomActive(false);
      toast.error(appCollabCopy.error.joinFailed, { message: collabErrorMessage(err) });
      logError('collab.room.join', err);
    }
  }, [
    activeIndex,
    activeWorkflow.id,
    appCollabCopy,
    authUser,
    openCloudWorkflow,
    requestCollabAuth,
    setAuthUser,
    setCollabRoomActive,
    setRequestedWorkflowId,
    updateWorkflow,
  ]);

  useEffect(() => {
    if (!pendingCollabAction || !authReady || !authUser) return;
    const action = pendingCollabAction;
    setPendingCollabAction(null);
    if (action.type === 'create') {
      void handleCreateCollabSession();
    } else {
      void handleJoinCollabSession(action.target);
    }
  }, [authReady, authUser, handleCreateCollabSession, handleJoinCollabSession, pendingCollabAction]);

  useDeepLinkJoin({ onJoin: handleJoinCollabSession });

  // ---------------------------------------------------------------------------
  // AUTO-JOIN. A collaboration link (?workflow=<id>&invite=<token>) connects
  // without requiring the user to click "Join". Local mode reuses the normal
  // join handler once settings/auth/config are ready (StrictMode-safe via the
  // once-ref). The cloud editor redeems share-link invites instead: a stored
  // guest name goes straight in; otherwise the AuthDialog offers name-or-login
  // (login keeps the user in this same workflow — the Clerk modal is in-page,
  // so the join simply resumes with the session established).
  // ---------------------------------------------------------------------------
  const autoJoinDoneRef = useRef(false);
  useEffect(() => {
    if (autoJoinDoneRef.current || !initialCollabTarget) return;
    if (!settingsReady || !authReady || !configResolved) return;
    autoJoinDoneRef.current = true;
    if (editorMode) return; // cloud invites redeem below
    void handleJoinCollabSession(initialCollabTarget);
  }, [initialCollabTarget, settingsReady, authReady, configResolved, editorMode, handleJoinCollabSession]);

  const [cloudInvitePromptOpen, setCloudInvitePromptOpen] = useState(false);
  const completeCloudInvite = useCallback(async (name: string | null) => {
    const target = initialCollabTarget;
    if (!target?.inviteToken) return;
    try {
      const { session, workflow } = await joinCloudInvite(target.inviteToken, name);
      setRequestedWorkflowId(target.workflowId);
      if (session.member) {
        // Logged-in member of the owning team: standard team path.
        if (!await openCloudWorkflow(target.workflowId)) {
          toast.error(appCollabCopy.error.joinFailed);
          return;
        }
        setSetting('bionodulo.collab.enabled', true);
        setCollabRoomActive(true);
        toast.success(appCollabCopy.toast.joined, { message: appCollabCopy.cloudCollabOn() });
        return;
      }
      // Guest: adopt the shared definition + the pre-minted room session.
      const definition = workflow.definition as Workflow | undefined;
      if (definition && Array.isArray(definition.nodes)) {
        updateWorkflow(activeIndex, { ...definition, id: target.workflowId, name: workflow.name || definition.name });
      } else {
        updateWorkflow(activeIndex, { id: target.workflowId, name: workflow.name });
      }
      setCloudInviteSessionAtom(session);
      setSetting('bionodulo.collab.enabled', true);
      setCollabRoomActive(true);
      toast.success(appCollabCopy.toast.joined, {
        message: session.role === 'viewer'
          ? appCollabCopy.joinedAsViewer()
          : appCollabCopy.joinedAsEditor(),
      });
    } catch (err) {
      toast.error(appCollabCopy.error.joinFailed, { message: err instanceof Error ? err.message : String(err) });
      logError('collab.invite.join', err);
    }
  }, [initialCollabTarget, activeIndex, appCollabCopy, openCloudWorkflow, setCloudInviteSessionAtom, setCollabRoomActive, setRequestedWorkflowId, updateWorkflow]);

  const cloudInviteLoginPendingRef = useRef(false);
  const cloudInviteUser = useAtomValue(authUserAtom);
  useEffect(() => {
    if (!cloudInviteLoginPendingRef.current) return;
    if (!cloudInviteUser) return;
    cloudInviteLoginPendingRef.current = false;
    void completeCloudInvite(null);
  }, [cloudInviteUser, completeCloudInvite]);

  const cloudInviteAutoRef = useRef(false);
  const [cloudShareLink, setCloudShareLink] = useState<string | null>(null);
  useEffect(() => {
    if (cloudInviteAutoRef.current || !editorMode) return;
    if (!initialCollabTarget?.inviteToken || !configResolved) return;
    cloudInviteAutoRef.current = true;
    const stored = storedGuestName();
    if (stored) {
      void completeCloudInvite(stored);
    } else {
      setCloudInvitePromptOpen(true);
    }
  }, [editorMode, initialCollabTarget?.inviteToken, configResolved, completeCloudInvite]);

  const handleLeaveCollabSession = useCallback(() => {
    setSetting('bionodulo.collab.enabled', false);
    setCollabRoomActive(false);
    setRequestedWorkflowId(null);
    setPendingCollabAction(null);
    clearCollabLinkParams();
    // Drop any cross-machine tunnel base so a subsequent LOCAL room routes its
    // collab REST/WS to loopback again (a joined tunnel is dead once we leave).
    setCollabRemoteBase(null);
    toast.info(appCollabCopy.toast.stopped, { message: appCollabCopy.toast.offlineModeRestored });
  }, [appCollabCopy, setCollabRoomActive, setRequestedWorkflowId]);

  const handleCollabAuthClose = useCallback(() => {
    if (pendingCollabAction && !authUser) {
      setPendingCollabAction(null);
      setCollabRoomActive(false);
      setSetting('bionodulo.collab.enabled', false);
    }
    handleAuthClose();
  }, [authUser, handleAuthClose, pendingCollabAction, setCollabRoomActive]);

  const followPresenceUser = useCallback(async (sessionId: string | null) => {
    if (!sessionId) {
      setFollowingUserId(null);
      return;
    }
    const presence = livePresenceUsers.find(user => user.session_id === sessionId)
      ?? livePresenceUsers.find(user => user.user_id === sessionId);
    if (presence?.workflow_id) {
      const workflowName = appCollabCopy.workflowFallback(presence.workflow_id);
      let snapshotWorkflow: Workflow | null = null;
      try {
        snapshotWorkflow = await fetchCollabSnapshot(presence.workflow_id, workflowName);
      } catch (err) {
        logError('collab.snapshot.fetch', err);
        // Realtime sync remains the source of truth if the snapshot endpoint is unavailable.
      }
      if (presence.workflow_id !== activeWorkflowId) {
        const targetWorkflow = snapshotWorkflow ?? emptySharedWorkflow(presence.workflow_id, workflowName);
        const existingIndex = workflows.findIndex(workflow => workflow.id === presence.workflow_id);
        suppressLocalSeedForWorkflowRef.current = presence.workflow_id;
        if (existingIndex >= 0) {
          if (snapshotWorkflow) {
            setWorkflow(existingIndex, () => snapshotWorkflow);
          }
          setActiveIndex(existingIndex);
        } else {
          addWorkflow(targetWorkflow);
        }
        const url = new URL(window.location.href);
        url.searchParams.set('workflow', presence.workflow_id);
        window.history.replaceState({}, '', url);
      } else if (snapshotWorkflow) {
        setWorkflow(activeIndex, () => snapshotWorkflow);
      }
      if (snapshotWorkflow) {
        canvasRef.current?.frameWorkflow(presence.workflow_id);
      }
      const targetAwareness = collabActiveUsers.find(candidate => (
        candidate.user.sessionId === presence.session_id || candidate.user.id === presence.user_id
      ));
      if (targetAwareness?.viewport) {
        canvasRef.current?.setViewport(targetAwareness.viewport);
      }
    }
    setFollowingUserId(presence?.session_id ?? sessionId);
  }, [activeIndex, activeWorkflowId, addWorkflow, appCollabCopy, collabActiveUsers, fetchCollabSnapshot, livePresenceUsers, setActiveIndex, setWorkflow, workflows]);

  // Host prerequisite status
  const [hostStatus, setHostStatus] = useAtom(hostStatusAtom);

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

  const cloudAccount = useAtomValue(cloudAccountAtom);
  useCloudCredits({
    eligible: editorMode || (Boolean(authUser) && Boolean(cloudConfig?.accountUrl)),
    teamId: cloudConfig?.team?.id ?? null,
  });

  useRunQueueBootstrap(hostFeaturesEnabled);

  // History and pending edits are invalidated before an owner/document can paint.
  const canvasRef = useRef<WorkflowCanvasRef>(null);
  const getHistoryViewport = useCallback(() => canvasRef.current?.getViewport(), []);
  const {
    queuePatch: queueHistoryPatch, pushHistory, commitPatch: commitHistoryPatch, isCurrent: isCurrentHistory, undo, redo,
    begin: beginHistory, end: endHistory,
  } = useOwnedWorkflowHistory({
    owner: browserStorageOwnership,
    documentId: activeWorkflowId,
    workflow: activeWorkflow,
    getViewport: getHistoryViewport,
    apply: (state) => {
      if (bridgeRef.current) {
        bridgeRef.current.onNodesChanged(state.nodes);
        bridgeRef.current.onEdgesChanged(state.edges);
        bridgeRef.current.onGroupsChanged(state.groups);
      }
      updateWorkflow(activeIndex, {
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
  const activeDirty = dirtyIds.has(activeWorkflow.id);
  const hasUnsavedWorkflows = dirtyIds.size > 0;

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

  const [promptBeforeInstall] = useSetting('bionodulo.dependencies.promptBeforeInstall');
  const [snapToGrid] = useSetting('bionodulo.snapToGrid');
  const [showMinimap] = useSetting('bionodulo.showMinimap');

  const updateActive = useCallback((partial: Partial<Workflow>) => {
    updateWorkflow(activeIndex, partial);
  }, [activeIndex, updateWorkflow]);

  const handleNodesChange = useCallback((nodes: WorkflowNode[]) => {
    if (!queueHistoryPatch({ nodes })) return;
    if (bridgeRef.current) {
      bridgeRef.current.onNodesChanged(nodes);
    }
    updateActive({ nodes });
  }, [updateActive, queueHistoryPatch]);

  const handleEdgesChange = useCallback((edges: Workflow['edges']) => {
    if (!queueHistoryPatch({ edges })) return;
    if (bridgeRef.current) {
      bridgeRef.current.onEdgesChanged(edges);
    }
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
      void mcp.host.context(record(contextDraft({ workflow: activeWorkflow, team_id: mcp.teamId,
        run_id: hostRun?.id, save_pending: Boolean(cloudSaveStates[activeWorkflow.id || '']) }))).catch(error => {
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
    showNode: nodeId => canvasRef.current?.focusNode(nodeId),
    runOnCloud: editorMode ? undefined : () => { void handleRunOnCloud(); },
  };
  const runMode = editorMode ? 'cloud' : 'local';
  const handleRun = () => submitWorkflowRun({
    workflow: activeWorkflow, mode: runMode, batch: getDefaultStore().get(batchCountAtom),
    dryRun: dryRunPreview, resumeCheckpoint: resumeCheckpoint?.checkpoint,
  }, runHost);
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
  // is opened again.
  const savedViewport = useCallback((workflowId: string) => workflowDocuments.viewport(workflowId), []);
  const rememberViewport = useCallback((workflowId: string, viewport: { x: number; y: number; scale: number }) => {
    workflowDocuments.setViewport(workflowId, viewport);
  }, []);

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
  // anything and needs no question.
  const handleLoadTemplate = useCallback(async (template: TemplateInfo, source: 'gallery' | 'link' = 'gallery'): Promise<boolean> => {
    const intoOpenTab = source === 'link'
      ? templateLinkFillsOpenTab(activeWorkflowRef.current, dirtyIdsRef.current.has(activeWorkflowRef.current.id))
      : collabSessionActive || editorMode;
    if (source === 'gallery' && !await confirmTemplateReplace(template)) return false;
    logTelemetry('template.load', { id: template.id, name: template.name, category: template.category });
    const wf = await fetchTemplateWorkflow(template);
    if (!wf || browserStorageScopeRef.current !== browserStorageOwnership) {
      return true;
    }
    let openedId = activeWorkflowId;
    if (intoOpenTab) {
      // Keep the SAME workflow id and replace its content. Collab needs this so
      // a shared room stays on one id; the cloud editor needs it so the template
      // persists to the workflow row the tab already has.
      const sharedWorkflow = withWorkflowId(wf, activeWorkflowId);
      // Replace the tab's document instead of shallow-merging it. A template
      // without parameters must not inherit runtime parameters from the
      // workflow that was open before it.
      setWorkflow(activeIndex, () => sharedWorkflow);
      if (collabSessionActive) {
        if (collabDoc) {
          workflowToDoc(sharedWorkflow, collabDoc);
        }
        void publishCollabWorkflowSnapshot(sharedWorkflow);
      } else {
        // As a template opened in a tab of its own: nothing to save yet (no-op in the hosted editor).
        markSaved(normalizeWorkflow(sharedWorkflow));
      }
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
  }, [activeIndex, activeWorkflowId, addWorkflow, collabDoc, collabSessionActive, confirmTemplateReplace, editorMode, markSaved, publishCollabWorkflowSnapshot, setWorkflow, t, browserStorageScope, browserStorageOwnership]);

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
    } else if (collabEnabled) {
      setRequestedWorkflowId(entry.id);
    }
  }, [collabEnabled, handleLoadTemplate, setRequestedWorkflowId]);

  const handleImport = useCallback((wf: Workflow) => {
    if (browserStorageScopeRef.current !== browserStorageOwnership) return;
    logTelemetry('workflow.import', { name: wf.name, nodes: wf.nodes?.length ?? 0 });
    // A collaboration session replaces the shared tab's content; otherwise the
    // import opens in a tab of its own, with an id addWorkflow keeps distinct.
    let openedId = activeWorkflowId;
    if (collabSessionActive) {
      const sharedWorkflow = withWorkflowId(wf, activeWorkflowId);
      updateWorkflow(activeIndex, sharedWorkflow);
      if (collabDoc) {
        workflowToDoc(sharedWorkflow, collabDoc);
      }
      void publishCollabWorkflowSnapshot(sharedWorkflow);
    } else {
      openedId = addWorkflow(wf);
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
  }, [activeIndex, activeWorkflowId, addWorkflow, collabDoc, collabSessionActive, publishCollabWorkflowSnapshot, t, updateWorkflow, browserStorageScope, browserStorageOwnership]);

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
    setWorkflow(activeIndex, () => sharedWorkflow);
    if (collabSessionActive) {
      if (collabDoc) {
        workflowToDoc(sharedWorkflow, collabDoc);
      }
      void publishCollabWorkflowSnapshot(sharedWorkflow);
    }
  }, [activeIndex, activeWorkflowId, collabDoc, collabSessionActive, publishCollabWorkflowSnapshot, setWorkflow]);

  const handleRenameTab = useCallback((index: number, name: string) => {
    updateWorkflow(index, { name });
  }, [updateWorkflow]);

  const handleDuplicateTab = useCallback((index: number) => {
    const wf = workflows[index];
    if (!wf) return;
    const dup = duplicateWorkflow(wf, createWorkflowId(),
      t('workflowTabs.duplicateName', { name: wf.name || t('common.untitled') }));
    addWorkflow(dup);
  }, [workflows, addWorkflow, t]);

  const handleReorderTabs = useCallback((from: number, to: number) => {
    reorderWorkflows(from, to);
  }, [reorderWorkflows]);

  // Every way of closing tabs (tab strip, its context menu, the palette) asks
  // once per batch before discarding unsaved work.
  const requestCloseTabs = useCallback(async (ids: string[]) => {
    const closing = new Set(ids);
    const closingWorkflows = workflows.filter(wf => closing.has(wf.id));
    if (closingWorkflows.length === 0) return;
    const unsaved = closingWorkflows.filter(wf => dirtyIds.has(wf.id));
    if (unsaved.length > 0) {
      const names = unsaved.map(wf => wf.name || t('workflowTabs.thisWorkflow'));
      const ok = await confirmDialog(unsaved.length === 1 ? {
        title: t('workflowTabs.closeUnsavedTitle'),
        message: t('workflowTabs.closeUnsavedMessage', { name: names[0] }),
        confirmLabel: t('common.close'),
        tone: 'danger',
      } : {
        title: t('workflowTabs.closeUnsavedManyTitle'),
        message: t('workflowTabs.closeUnsavedManyMessage', { count: unsaved.length, names: names.join(', ') }),
        confirmLabel: t('common.close'),
        tone: 'danger',
      });
      if (!ok) return;
    }
    closeTabs(closingWorkflows.map(wf => wf.id));
  }, [workflows, dirtyIds, closeTabs, t]);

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
      activeWorkflowId: activeWorkflow.id ?? null,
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

  useWorkflowSnapshot({
    workflow: activeWorkflow,
    collabActive: collabSessionActive,
    publishCollabSnapshot: publishCollabWorkflowSnapshot,
    storageScope: browserStorageScope,
  });

  const workflowResolveKey = useMemo(() => JSON.stringify({
    id: activeWorkflow.id,
    nodes: activeWorkflow.nodes.map(node => [
      node.id,
      node.type,
      node.params,
      node.ui?.muted,
      node.ui?.bypassed,
    ]),
    edges: activeWorkflow.edges.map(edge => [
      edge.from.node,
      edge.from.output,
      edge.to.node,
      edge.to.input,
    ]),
  }), [activeWorkflow.id, activeWorkflow.nodes, activeWorkflow.edges]);

  // Auto-validate and resolve on workflow change. Notes / reroutes are
  // visual-only and the backend executor already filters them out, so a
  // workflow that contains only notes should be treated as "empty" for
  // resolve/validate purposes.
  useEffect(() => {
    const realNodes = (latestWorkflowRef.current.nodes || []).filter(
      n => n.type !== 'note' && n.type !== 'reroute',
    );
    if (realNodes.length === 0) {
      clearResolveReport();
      return;
    }
    const timer = setTimeout(() => {
      const workflow = latestWorkflowRef.current;
      validate(workflow);
      void resolve(workflow);
    }, 2000);
    return () => clearTimeout(timer);
  }, [workflowResolveKey, validate, resolve, clearResolveReport]);

  const latestRun = useAtomValue(latestRunAtom);
  const { queueMode, setQueueMode } = useQueueMode({
    enabled: !editorMode,
    dirty: activeDirty,
    submitting,
    activeNodes: activeWorkflow.nodes,
    latestRun,
    activeWorkflowId: activeWorkflow.id,
    triggerRun: handleRun,
  });

  useEffect(() => {
    const handler = (event: BeforeUnloadEvent) => {
      // Snapshot the current tab's viewport so refreshing doesn't reset it.
      const currentId = workflows[activeIndex]?.id;
      if (currentId) {
        const vp = canvasRef.current?.getViewport?.();
        if (vp) workflowDocuments.setViewport(currentId, vp);
      }
      if (!hasUnsavedWorkflows) return;
      event.preventDefault();
      event.returnValue = '';
    };
    window.addEventListener('beforeunload', handler);
    return () => window.removeEventListener('beforeunload', handler);
  }, [activeIndex, hasUnsavedWorkflows, workflows]);

  // A tab switch drops the previous tab's dependency report.
  useEffect(() => {
    clearResolveReport();
  }, [activeIndex, clearResolveReport]);

  const workflowNamesKey = useMemo(() => workflowNameSignature(workflows), [workflows]);
  const workflowTabs = useMemo(() => workflows.map(wf => ({
    id: wf.id,
    name: wf.name || t('common.untitled'),
    dirty: dirtyIds.has(wf.id),
  })), [workflowNamesKey, t, dirtyIds]);
  const activeNodeTypeKey = useMemo(() => nodeTypeSignature(activeWorkflow.nodes), [activeWorkflow.nodes]);
  const missingTypesKey = useMemo(() => {
    const missingTypes = new Set<string>();
    for (const item of resolveReport?.missing_nodes ?? []) missingTypes.add(item.node_type);
    for (const item of resolveReport?.missing_executables ?? []) item.node_types.forEach(type => missingTypes.add(type));
    for (const item of resolveReport?.missing_packages ?? []) item.node_types.forEach(type => missingTypes.add(type));
    for (const item of resolveReport?.missing_r_packages ?? []) item.node_types.forEach(type => missingTypes.add(type));
    return JSON.stringify([...missingTypes].sort());
  }, [resolveReport]);
  const missingDependencyNodeIds = useMemo(() => {
    const missingTypes = new Set<string>(JSON.parse(missingTypesKey) as string[]);
    return new Set(activeWorkflow.nodes.filter(node => missingTypes.has(node.type)).map(node => node.id));
  }, [activeNodeTypeKey, missingTypesKey]);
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
      showNode: nodeId => canvasRef.current?.focusNode(nodeId),
      showResults: runId => {
        const run = getRuns().find(candidate => candidate.run_id === runId);
        const onCanvas = new Set(activeWorkflowRef.current.nodes.map(node => node.id));
        const done = new Set(run?.node_statuses
          .filter(node => node.status === 'completed' || node.status === 'cached')
          .map(node => node.node_id));
        // The last step of the run is where its result is.
        const last = [...(run?.execution_plan ?? [])].reverse().find(nodeId => done.has(nodeId) && onCanvas.has(nodeId));
        if (last) canvasRef.current?.focusNode(last);
        else setRunsDrawerOpen(true);
      },
      showConsole: runId => (runId ? showRunLog(runId) : showConsole()),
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
    collab: {
      collabEnabled,
      collabConnected,
      collabConnecting,
      collabShareLink,
      hasJoinLink: hasPendingJoinLink,
      onCreateCollabSession: handleCreateCollabSession,
      onJoinCollabSession: () => void handleJoinCollabSession(activeCollabJoinTarget),
      onLeaveCollabSession: handleLeaveCollabSession,
    },
  };

  return (
    <EditorShell
      overlays={(
        <>
          {editorMode && <CloudLogPersistence storageKey={cloudLogsKey} />}
          {doiUploadRequest && <DoiUploadOverlay request={doiUploadRequest} />}
          <AuthDialog
            isOpen={showAuthDialog || cloudInvitePromptOpen}
            cloud={cloudInvitePromptOpen || editorMode}
            onLogin={cloudInvitePromptOpen
              ? (name) => { setCloudInvitePromptOpen(false); void completeCloudInvite(name); }
              : handleAuthLogin}
            onLoginWithAccount={clerk.clerkEnabled
              ? () => {
                  // In-page Clerk modal: after sign-in the session cookie is set and
                  // redeeming the invite will classify the user as a team member.
                  setCloudInvitePromptOpen(false);
                  clerk.openSignIn();
                  // The join retries once the Clerk session lands (see effect below).
                  cloudInviteLoginPendingRef.current = true;
                }
              : undefined}
            onClose={() => {
              if (cloudInvitePromptOpen) setCloudInvitePromptOpen(false);
              else handleCollabAuthClose();
            }}
          />
          <InviteDialog />
        </>
      )}
      topBar={{
        validationValid: validation.valid,
        validationErrors: validation.errors,
        queueMode,
        onQueueModeChange: setQueueMode,
        dryRunPreview,
        onDryRunPreviewChange: setDryRunPreview,
        onHostFullscreen: mcp?.host.canFullscreen?.() ? () => { void mcp.host.fullscreen?.().catch(error => toast.error(t('mcpHost.fullScreenFailed'), { message: String(error) })); } : undefined,
        resumeCheckpointLabel: resumeCheckpoint?.label ?? null,
        onResumeCheckpointClear: () => setResumeCheckpoint(null),
        collabControls: (
          <CollabBadge
            onToggleComments={toggleComments}
            enabled={collabEnabled}
            connected={collabConnected}
            connecting={collabConnecting}
            activeUsers={collabActiveUsers}
            liveUsers={livePresenceUsers}
            currentUserId={currentUser.id}
            currentSessionId={collabSessionId}
            currentWorkflowId={activeWorkflowId}
            workflowNames={knownWorkflowNames}
            followingUserId={followingUserId}
            onFollow={followPresenceUser}
            onOpenSettings={() => openPanel('settings')}
            onCreateSession={handleCreateCollabSession}
            onJoinSession={() => void handleJoinCollabSession(activeCollabJoinTarget)}
            onLeaveSession={handleLeaveCollabSession}
            hasJoinLink={hasPendingJoinLink}
            shareLink={cloudShareLink || collabShareLink}
            reconnectAttempt={collabReconnectAttempt}
            error={collabError}
            offline={collabOffline}
            editorMode={editorMode}
            credits={cloudAccount?.credits.remaining ?? null}
            canInvite={Boolean(authUser) && (editorMode || Boolean(cloudConfig?.accountUrl))}
          />
        ),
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
      banners={{
        hostStatus: !cloudMode && !editorMode && hostStatus && !hostStatus.ready ? hostStatus : null,
        resolveReport: !editorMode || promptBeforeInstall ? resolveReport : null,
        workflow: activeWorkflow,
        onRecheckHost: async () => {
          try {
            const raw = await apiGet<unknown>('/api/host_status?refresh=true');
            const result = safeValidateHostStatus(raw);
            if (result.ok) setHostStatus(result.value as HostStatus);
            else logError('host_status.recheck.validate', result.error);
          } catch { /* offline */ }
        },
        onResolve: () => { resolve(activeWorkflow); },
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
            collabUsers={collabActiveUsers}
            currentUserId={currentUser.id}
            currentUserName={currentUser.name}
            currentUserColor={currentUser.color}
            onCollabCursor={collabSessionActive ? setCollabCursor : undefined}
            onCollabSelection={collabSessionActive ? setCollabSelection : undefined}
            nodeComments={workflowComments}
            onAddComment={handleAddComment}
            onResolveComment={handleResolveComment}
            onDeleteComment={handleDeleteComment}
            savedViewport={savedViewport}
            onLeaveWorkflow={rememberViewport}
          />
        </ErrorBoundary>
      )}
      statusIsland={{ workflow: activeWorkflow, systemStats: hostFeaturesEnabled, doi: doiTelemetry }}
      console={{ onClearLogs: clearLogs, nodeNames, objectInfo, editorMode }}
      panelHost={panelHost}
      collabModals={{
        activeWorkflowId,
        activeWorkflowRef,
        updateWorkflow: next => updateWorkflow(activeIndex, next),
        bridgeRef,
        focusNode: nodeId => canvasRef.current?.focusNode(nodeId),
        currentUser,
        collabEnabled,
        collabInviteToken: activeInviteToken,
        collabShareLink,
        onCreateCollabSession: handleCreateCollabSession,
        publishCollabWorkflowSnapshot,
        comments: workflowComments,
        onAddComment: handleAddComment,
        onResolveComment: handleResolveComment,
        onDeleteComment: handleDeleteComment,
      }}
      modalShell={{
        workflow: activeWorkflow,
        objectInfo,
        updateWorkflow: next => updateWorkflow(activeIndex, next),
        importWorkflow: handleImport,
        applyWorkflow: handleApplyWorkflow,
        markExported: markSaved,
        submitBatch: handleBatchSheetSubmit,
        focusNode: nodeId => canvasRef.current?.focusNode(nodeId),
        openRecent: openRecentFromGettingStarted,
        openCloudWorkflow: id => { void openCloudWorkflow(id); },
        newCloudWorkflow: () => { void newCloudWorkflow(); },
      }}
    />
  );
}
