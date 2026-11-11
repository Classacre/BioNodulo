import { runDoiFlow, type DoiUploadRequest } from './doi/doiFlow';
import { DoiUploadOverlay } from './doi/DoiUploadOverlay';
import DynamicIsland, { EMPTY_DOI_TELEMETRY, type DoiTelemetry } from './components/canvas/DynamicIsland';
import { useState, useCallback, useEffect, useLayoutEffect, useRef, useMemo, lazy, Suspense, type ReactNode } from 'react';
import { useAtom, useAtomValue, useSetAtom } from 'jotai';
import { useTranslation } from 'react-i18next';
import TopBar from './components/layout/TopBar';
import LeftRail, { type RailTab } from './components/layout/LeftRail';
import WorkflowTabs from './components/layout/WorkflowTabs';
import BottomConsole from './components/layout/BottomConsole';
import ConsolePanelSlot from './components/layout/ConsolePanelSlot';
import RunsDrawer from './components/layout/RunsDrawer';
import ErrorBoundary from './components/layout/ErrorBoundary';
import WorkflowCanvas, { type WorkflowCanvasRef } from './components/canvas/WorkflowCanvas';

import type { TemplateSaveDraft } from './components/panels/TemplatesPanel';
import { cloudLogStorageKey, useCloudLogStorage, useCloudScopeReset } from './hooks/cloud/useCloudLogStorage';
import { cloudNodeOutputsAtom } from './state/cloudPreview';
import { cloudExecutedGraphOutput, deriveCloudNodeOutputs, latestCloudRunForWorkflow, parseCloudPreviewGraph } from './utils/cloudPreview';

// Cloud editor live collaboration (Yjs over the Cloudflare Durable-Objects
// Worker). When set, collab "rooms" are implicit (team + workflow) — there is no
// local FastAPI room/share backend to call.
const CLOUD_COLLAB = !getMcpRuntime() && (import.meta.env.VITE_COLLAB_PROVIDER || '').trim() === 'durable-objects';

const SettingsPanel = lazy(() => import('./components/panels/SettingsPanel'));
const TemplatesPanel = lazy(() => import('./components/panels/TemplatesPanel'));
const EnvironmentPanel = lazy(() => import('./components/panels/EnvironmentPanel'));
const RuntimeArtifactsPanel = lazy(() => import('./components/panels/RuntimeArtifactsPanel'));
const HPCPanel = lazy(() => import('./components/panels/HPCPanel'));
const NodeLibraryPanel = lazy(() => import('./components/panels/NodeLibraryPanel'));
const WorkspacePanel = lazy(() => import('./components/panels/WorkspacePanel'));
const UserPanel = lazy(() => import('./components/panels/UserPanel'));
const ComputePanel = lazy(() => import('./components/panels/ComputePanel'));
import type { SampleSheetRun } from './components/modals/BatchSampleSheetModal';
import MissingDependenciesBanner from './components/layout/MissingDependenciesBanner';
import HostPrerequisitesBanner from './components/layout/HostPrerequisitesBanner';
import Icon from './components/ui/Icon';
import TransferWindow from './components/cloud/TransferWindow';
import { collectLocalInputArtifacts, baseName } from './utils/workflowFiles';
import {
  localDirectorySize,
  localFileSize,
  uploadWorkspaceDirectoryToCloud,
  uploadWorkspaceFileToCloud,
} from './api/cloudFiles';
import {
  CommandPaletteHost,
  ConfirmDialogHost,
  KeyboardShortcutsModal,
  Spinner,
  alertDialog,
  confirmDialog,
  promptDialog,
  toast,
  toggleCommandPalette,
  type CommandItem,
} from './components/ui';
import { useSettings } from './hooks/settings';
import { newNodePosition } from './state/canvasViewport';
import { nodePreviewsAtom } from './state/nodePreviews';
import { deriveLatestPreviews } from './utils/nodePreview';
import { offerUpdateOnStartup } from './utils/appUpdate';
import { useObjectInfo } from './hooks/data';
import { useRegistryNodeHydration } from './hooks/data/useRegistryNodeHydration';
import { useWebSocket } from './hooks/useWebSocket';
import { usePanelLayout } from './hooks/usePanelLayout';
import { useResponsiveEditorLayout } from './hooks/useResponsiveEditorLayout';
import { activateConsolePanel, consoleChromeFits, consoleHidesRailPanel, consolePanelLayout, fitDockedPanels } from './utils/panelLayout';
import { useHPC } from './hooks/useHPC';
import { useAutoSave, useQueueMode, useWorkflow, useWorkflowMessages } from './hooks/workflow';
import type { CheckpointRecord } from './hooks/workflow/useWorkflowRuntimeArtifacts';
import { useOwnedWorkflowHistory, useOwnershipEpoch } from './hooks/workflow/useOwnedWorkflowHistory';
import { useInsertWorkflowSnippet } from './hooks/workflow/useInsertWorkflowSnippet';
import { useAuth, useCollabPolling, useDeepLinkJoin } from './hooks/collab';
import { useCollabRoomTarget } from './hooks/collab/useCollabRoomTarget';
import { useCloudConfig, useClerkAuth } from './hooks/cloud';
import { useGlobalShortcut, useKeybindings, useRegisteredCommands } from './hooks/ui';
import { usePaletteTheme } from './hooks/usePaletteTheme';
import { logError } from './state/logging';
import { bootProgress, bootDone } from './state/bootLoader';
import { usePanelRegistry } from './state/panels';
import { paletteDisplayName } from './state/palettes';
import { getRecentWorkflows, rememberRecentWorkflow } from './state/recentWorkflows';
import { resolveBrowserStorageScope } from './utils/browserStorageScope';
import { renderRecentThumbnail } from './utils/workflowThumbnail';
import { resolveWorkflowName, suggestWorkflowName } from './utils/workflowNaming';
import { duplicateWorkflow } from './utils/duplicateWorkflow';
import { buildShareUrl, readWorkflowFromHash, clearShareHash } from './utils/workflowShare';
import { nodeCategoryDisplayLabel } from './utils/nodeCategories';
import { redactSecrets } from './utils/redaction';
import {
  CLOUD_CREDITS_POLL_HIDDEN_MS,
  CLOUD_CREDITS_POLL_VISIBLE_MS,
  CLOUD_RUN_POLL_HIDDEN_MS,
  CLOUD_RUN_POLL_VISIBLE_MS,
  startVisibilityAwarePolling,
} from './utils/pollingPolicy';
import { makeConsoleActionCopy } from './utils/consoleActionCopy';
import { makeAppFileActionCopy } from './utils/appFileActionCopy';
import { promptWorkflowRunParameters } from './utils/workflowParameters';
import { makeAppCollabCopy } from './collab/appCollabCopy';
import { appWebSocketUrl } from './utils/appBase';
import { maybeSuggestCloud } from './utils/cloudSuggestion';
import { logTelemetry } from './state/telemetry';
import { installDomOverlayBridge } from './state/overlays';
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
  WorkflowYjsBridge, useCollab, workflowToDoc, docToWorkflow,
  CollabBadge,
  getUserColor, getToken, clearToken, AuthDialog,
} from './collab';
import { recoverAndReprompt } from './collab/collabAuthRecovery';
import { setCollabRemoteBase } from './collab/remoteBase';
import { defaultsFor, valuesFromUnknownRecord } from './utils';
import { apiGet, apiGetText, apiPost, apiDelete, ApiError } from './api/client';
import { cancelCloudRun, getCloudRun, getCloudRunForPolling, getCloudCredits, getCloudOutputPreview, type CloudRunInputs } from './api/website';
import { createCloudWorkflow, saveCloudWorkflow, listCloudRunSummaries, CloudRunSubmissionError, type CloudRunSummary } from './api/website';
import {
  mapCloudRunStatus,
  isTerminalCloudStatus,
  deriveCloudNodeStatuses,
  buildCloudNodeStatuses,
  nodeIdFromTag,
  stripNodeTag,
  cloudRunWorkflowKey,
  canProjectCloudRunOntoWorkflow,
} from './utils/cloudRunStatus';
import InviteDialog from './collab/InviteDialog';
const OpenWorkflowModal = lazy(() => import('./components/modals/OpenWorkflowModal'));
import { safeValidateHostStatus, safeValidateRunsList } from './api/validators';
import { instantiateBlueprint } from './state/subgraphLibrary';
import { getLocalTemplateWorkflow, isCuratedTemplateInputArtifact } from './localTemplates';
import {
  computeSpecAtom,
  authUserAtom,
  cloudConfigAtom,
} from './state/appAtoms';
import { specToRunBody } from './utils/computeSpec';
import { openDocs } from './utils/links';
import {
  showExportAtom,
  showImportAtom,
  showBulkParamAtom,
  showDoctorAtom,
  showAIAtom,
  showBatchSheetAtom,
  showGettingStartedAtom,
  showShortcutsAtom,
  showShareDialogAtom,
  showInviteDialogAtom,
  showCommentsAtom,
  showOpenWorkflowAtom,
  consoleVisibleAtom,
  focusModeAtom,
} from './state/uiAtoms';
import {
  batchCountAtom,
  hostStatusAtom,
  isRunningAtom,
  logsAtom,
  nodeRunProgressAtom,
} from './state/runAtoms';
import { Modals } from './components/modals/Modals';
import { getMcpRuntime } from './mcp/runtime';
import { contextDraft } from './mcp/context';
import { record } from './mcp/host';
import { listCloudFiles, call as callWebsite } from './api/website';
import type { Workflow, WorkflowNode, HPCConfig, TemplateInfo, LogEntry, ResolveReport, HostStatus, RunRecord, NodeStatus } from './types';
import type { Comment, LivePresenceUser } from './collab';

const EMPTY_STRING_ARRAY: string[] = [];
type OpenPanelTab = Exclude<RailTab, null | 'console'>;
const CENTER_MENU_TABS = new Set<OpenPanelTab>(['settings', 'templates']);
const isCenterMenuTab = (tab: OpenPanelTab): boolean => CENTER_MENU_TABS.has(tab);
const PANEL_LABEL_KEYS: Partial<Record<OpenPanelTab, string>> = {
  data: 'panels.workspace',
  nodes: 'panels.nodes',
  templates: 'panels.templates',
  environments: 'panels.environment',
  runtimeArtifacts: 'panels.runtimeArtifacts',
  help: 'panels.helpWiki',
  settings: 'panels.settings',
  hpc: 'panels.hpc',
  user: 'panels.account',
  compute: 'panels.compute',
};

function workflowNameSignature(workflows: Workflow[]): string {
  return JSON.stringify(workflows.map(workflow => [workflow.id ?? '', workflow.name || 'Untitled']));
}

function recordSignature(record: Record<string, string>): string {
  return JSON.stringify(Object.entries(record).sort(([a], [b]) => a.localeCompare(b)));
}

function workflowExecutionPlan(workflow: Workflow, targetNodes?: string[]): string[] {
  const executable = workflow.nodes
    .filter(node => node.type !== 'note' && node.type !== 'reroute')
    .map(node => node.id);
  if (!targetNodes || targetNodes.length === 0) return executable;
  const targets = new Set(targetNodes);
  return executable.filter(nodeId => targets.has(nodeId));
}

function nodeTypeSignature(nodes: WorkflowNode[]): string {
  return JSON.stringify(nodes.map(node => [node.id, node.type]));
}

function nodeStatusSignature(statuses: NodeStatus[]): string {
  return JSON.stringify(statuses.map(status => [status.node_id, status.status]));
}

function createWorkflowId(): string {
  if (typeof crypto !== 'undefined' && crypto.randomUUID) {
    return crypto.randomUUID();
  }
  return `wf-${Date.now()}-${Math.random().toString(36).slice(2, 9)}`;
}

function withWorkflowId(workflow: Workflow, id = workflow.id || createWorkflowId()): Workflow {
  return { ...workflow, id };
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
  const { t, i18n } = useTranslation();
  const { get, getBool, set, ready: settingsReady } = useSettings();
  const {
    workflows, activeIndex, activeWorkflow, validation, resolveReport, runs,
    setWorkflow, updateWorkflow, addTab, addWorkflow, addCloudWorkflow, closeTab, reorderWorkflows, setActiveIndex,
    openCloudWorkflow, newCloudWorkflow,
    cloudSaveStates, retryCloudSave,
    validate, resolve, clearResolveReport, submitRun, addRun, updateRun, setRuns,
    cloudRestored, cloudLoadError,
  } = useWorkflow();
  // Theme is fully owned by the palette system (usePaletteTheme + state/palettes),
  // which applies the active palette and its light/dark class on load and on change.
  const { palettes, setPalette } = usePaletteTheme();
  const { getBinding } = useKeybindings();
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
      title: t('registry.restoreErrorTitle', 'Could not load bio.tools node details'),
      message: t('registry.restoreErrorMessage', {
        defaultValue: 'Details for {{count}} reference node(s) could not be loaded. Execution remains unavailable.',
        count: failedIds.length,
      }),
      actions: [{ label: t('registry.retry', 'Retry'), onClick: retryRegistryRestore, dismiss: true }],
    });
  }, [registryRestoreFailures, retryRegistryRestore, t]);
  const registeredPanels = usePanelRegistry();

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
  const collabEnabled = !getMcpRuntime() && getBool('bionodulo.collab.enabled');
  // Off by default: someone assembling a pipeline usually adds several nodes in
  // a row, and reopening the library each time is worse than the space it uses.
  // Offered because the panel does crowd a small screen.
  const closeLibraryAfterAdd = getBool('bionodulo.nodeLibrary.closeAfterAdd', false);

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
  // Selected cloud compute spec (Compute panel) sent with the next cloud run.
  const computeSpec = useAtomValue(computeSpecAtom);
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
  const shownCloudSaveErrorsRef = useRef(new Set<string>());
  useEffect(() => {
    const failed = new Set(Object.entries(cloudSaveStates)
      .filter(([, state]) => state.phase === 'error').map(([id]) => id));
    for (const id of shownCloudSaveErrorsRef.current) {
      if (!failed.has(id)) {
        toast.dismiss(`cloud-save-${id}`);
        shownCloudSaveErrorsRef.current.delete(id);
      }
    }
    for (const id of failed) {
      // The workflow hook provides revision conflicts with recovery actions;
      // keep that notice instead of replacing it with a generic save failure.
      if (cloudSaveStates[id]?.conflict) {
        shownCloudSaveErrorsRef.current.add(id);
        continue;
      }
      if (shownCloudSaveErrorsRef.current.has(id)) continue;
      shownCloudSaveErrorsRef.current.add(id);
      toast.show({
        id: `cloud-save-${id}`, tone: 'error', duration: 0, dismissible: true,
        title: t('cloudSave.failedTitle'),
        message: t('cloudSave.failedMessage'),
        actions: [{ label: t('cloudSave.retry'), onClick: () => retryCloudSave(id), dismiss: true }],
      });
    }
  }, [cloudSaveStates, retryCloudSave, t]);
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
  const setShowOpenWorkflow = useSetAtom(showOpenWorkflowAtom);
  // Latest per-node run previews, consumed by BioNode's inline preview band.
  const setNodePreviews = useSetAtom(nodePreviewsAtom);
  const setCloudNodeOutputs = useSetAtom(cloudNodeOutputsAtom);
  useEffect(() => {
    setNodePreviews(deriveLatestPreviews(runs.filter(run => run.options?.cloud !== true)));
  }, [runs, setNodePreviews]);
  const resetCollabOnStartupRef = useRef(false);

  useEffect(() => {
    if (!settingsReady || resetCollabOnStartupRef.current) return;
    resetCollabOnStartupRef.current = true;
    if (getBool('bionodulo.collab.enabled')) {
      set('bionodulo.collab.enabled', false);
    }
  }, [getBool, set, settingsReady]);

  useEffect(() => installDomOverlayBridge(), []);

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
            t('doiFlow.localDraftTitle', { defaultValue: 'Cloud save unavailable; this draft is local' }),
            { id: 'doi-local-draft', message: t('doiFlow.localDraftHint', { defaultValue: 'Keep this tab open. Sign in or retry cloud saving when available.' }) },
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
        const context = cloudConfig?.user?.id && cloudConfig?.team?.id ? {
          expectedUserId: cloudConfig.user.id,
          expectedTeamId: cloudConfig.team.id,
        } : null;
        if (!context) throw new Error('Cloud write identity unavailable');
        await saveCloudWorkflow(target, context);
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
          title: t('doiFlow.guestBannerTitle', { defaultValue: 'You are building as a guest' }),
          message: t('doiFlow.guestBannerMessage', { defaultValue: 'Sign in to save the workflow to your workspace.' }),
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
        t('doiFlow.interruptedTitle', { defaultValue: 'Paper workflow build stopped' }),
        { id: 'doi-flow', message: t('doiFlow.interruptedHint', { defaultValue: 'The workflow tab was closed or became unavailable. Open the DOI link again to retry.' }) },
      );
    });
  }, [editorMode, configResolved, objectInfoLoading, authUser, cloudConfig, cloudRestored, objectInfo, addWorkflow, addCloudWorkflow, openCloudWorkflow, setWorkflow, updateWorkflow, t]);

  const activeWorkflowId = useMemo(() => {
    if (activeWorkflow.id) return activeWorkflow.id;
    const existing = pendingWorkflowIdsRef.current.get(activeWorkflow);
    if (existing) return existing;
    const id = createWorkflowId();
    pendingWorkflowIdsRef.current.set(activeWorkflow, id);
    return id;
  }, [activeWorkflow]);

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
  const pendingWorkflowIdsRef = useRef<WeakMap<Workflow, string>>(new WeakMap());

  useEffect(() => {
    if (!activeWorkflow.id) {
      updateWorkflow(activeIndex, { id: activeWorkflowId });
    }
  }, [activeWorkflow.id, activeWorkflowId, activeIndex, updateWorkflow]);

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
    claimDrag: claimCollabDrag,
    releaseDrag: releaseCollabDrag,
    isShared: collabIsShared,
    error: collabError,
    reconnectAttempt: collabReconnectAttempt,
    offline: collabOffline,
  } = useCollab(collabWorkflowId, currentUser);

  const bridgeRef = useRef<WorkflowYjsBridge | null>(null);
  const suppressLocalSeedForWorkflowRef = useRef<string | null>(null);
  const activeWorkflowRef = useRef(activeWorkflow);
  const updateWorkflowRef = useRef(updateWorkflow);

  useEffect(() => { activeWorkflowRef.current = activeWorkflow; }, [activeWorkflow]);
  useEffect(() => { updateWorkflowRef.current = updateWorkflow; }, [updateWorkflow]);

  useEffect(() => {
    if (!collabDoc || collabConnecting) {
      bridgeRef.current?.unbind();
      bridgeRef.current = null;
      return;
    }
    const yNodes = collabDoc.getMap('nodes');
    const yEdges = collabDoc.getMap('edges');
    const yGroups = collabDoc.getMap('groups');
    const yComments = collabDoc.getMap('comments');
    const remoteHasWorkflow = yNodes.size > 0 || yEdges.size > 0 || yGroups.size > 0 || yComments.size > 0;
    if (remoteHasWorkflow) {
      const remoteWorkflow = docToWorkflow(collabDoc);
      updateWorkflowRef.current(activeIndex, {
        id: activeWorkflowId,
        name: remoteWorkflow.name || activeWorkflowRef.current.name,
        nodes: remoteWorkflow.nodes,
        edges: remoteWorkflow.edges,
        groups: remoteWorkflow.groups,
        parameters: remoteWorkflow.parameters,
        comments: remoteWorkflow.comments,
      });
    } else if (
      suppressLocalSeedForWorkflowRef.current !== activeWorkflowId
      && activeWorkflowRef.current.nodes.length > 0
    ) {
      workflowToDoc(activeWorkflowRef.current, collabDoc);
    }
    if (suppressLocalSeedForWorkflowRef.current === activeWorkflowId) {
      suppressLocalSeedForWorkflowRef.current = null;
    }
    const bridge = new WorkflowYjsBridge(collabDoc, {
      onNodesChange: (nodes) => updateWorkflowRef.current(activeIndex, { nodes }),
      onEdgesChange: (edges) => updateWorkflowRef.current(activeIndex, { edges }),
      onGroupsChange: (groups) => updateWorkflowRef.current(activeIndex, { groups }),
      onCommentsChange: (comments) => updateWorkflowRef.current(activeIndex, { comments }),
      getNodes: () => activeWorkflowRef.current.nodes,
      getEdges: () => activeWorkflowRef.current.edges,
      getGroups: () => activeWorkflowRef.current.groups,
      getComments: () => activeWorkflowRef.current.comments ?? [],
      onDragStart: claimCollabDrag,
      onDragEnd: releaseCollabDrag,
    });
    bridge.bind();
    bridgeRef.current = bridge;
    return () => {
      bridge.unbind();
      bridgeRef.current = null;
    };
  }, [activeWorkflowId, collabDoc, collabConnecting, activeIndex, claimCollabDrag, releaseCollabDrag]);

  // Phase 3 collaboration panels — App reads showAI / showComments for shell
  // class toggling.
  const showComments = useAtomValue(showCommentsAtom);
  const setShowComments = useSetAtom(showCommentsAtom);
  const [followingUserId, setFollowingUserId] = useState<string | null>(null);
  const [livePresenceUsers, setLivePresenceUsers] = useState<LivePresenceUser[]>([]);
  // Cross-workflow display names came from the (removed) comments REST feed; in
  // single-doc collab there is one workflow, so this stays empty and lookups
  // fall back to the active tab names.
  const workflowNames = useMemo<Record<string, string>>(() => ({}), []);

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
    set('bionodulo.collab.enabled', true);
    setPendingCollabAction(action);
    setShowAuthDialog(true);
  }, [set, setShowAuthDialog]);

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
      set('bionodulo.collab.enabled', true);
      setCollabRoomActive(true);
      try {
        const { link } = await createCloudInvite(activeWorkflowId || activeWorkflow.id || '', 'editor');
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
    const workflowForRoom = withWorkflowId(activeWorkflow, activeWorkflowId);
    if (activeWorkflow.id !== activeWorkflowId) {
      updateWorkflow(activeIndex, workflowForRoom);
    }
    set('bionodulo.collab.enabled', true);
    let publicBaseUrl = collabPublicBaseUrl;
    try {
      const room = await apiPost<{
        workflow_id: string;
        invite_token: string;
        role: string;
        public_url?: string | null;
      }>('/api/collab/rooms', { workflow_id: activeWorkflowId, role: 'editor' });
      let tunnelBase: string | null = room.public_url || publicBaseUrl || null;
      if (!tunnelBase) {
        try {
          const tun = await apiPost<{ public_url?: string | null }>('/api/collab/tunnel');
          tunnelBase = tun?.public_url || null;
        } catch {
          tunnelBase = null;
        }
      }
      if (tunnelBase) {
        setCollabPublicBaseUrl(tunnelBase);
        publicBaseUrl = tunnelBase;
      } else {
        setCollabPublicBaseUrl(publicBaseUrl || null);
      }
      setCollabInvite({ workflowId: room.workflow_id, inviteToken: room.invite_token });
      await apiPost(`/api/collab/workflows/${encodeURIComponent(room.workflow_id)}/snapshot`, {
        workflow: workflowForRoom,
      });
      setCollabRoomActive(true);
      const url = tunnelBase
        ? buildCloudLandingUrl({ cloudHost: CLOUD_HOST, tunnelBase, workflowId: room.workflow_id, inviteToken: room.invite_token })
        : buildCollabRoomUrl(room.workflow_id, room.invite_token, publicBaseUrl);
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
        set('bionodulo.collab.enabled', false);
        return;
      }
      set('bionodulo.collab.enabled', false);
      setCollabRoomActive(false);
      toast.error(appCollabCopy.error.createLinkFailed, { message: err instanceof Error ? err.message : String(err) });
      logError('collab.room.create', err);
    }
  }, [
    activeIndex,
    activeWorkflow,
    activeWorkflow.id,
    activeWorkflowId,
    appCollabCopy,
    authUser,
    collabSessionActive,
    collabPublicBaseUrl,
    setCollabRoomActive,
    requestCollabAuth,
    set,
    setAuthUser,
    setShowShareDialog,
    setShowInviteDialog,
    t,
    updateWorkflow,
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
      set('bionodulo.collab.enabled', true);
      setCollabRoomActive(true);
      toast.success(appCollabCopy.toast.joined, {
        message: t('collab.cloudCollabOn', { defaultValue: 'Live collaboration is on. Invite teammates to edit together.' }),
      });
      return;
    }
    set('bionodulo.collab.enabled', true);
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
        set('bionodulo.collab.enabled', false);
        return;
      }
      set('bionodulo.collab.enabled', false);
      setCollabRoomActive(false);
      toast.error(appCollabCopy.error.joinFailed, { message: err instanceof Error ? err.message : String(err) });
      logError('collab.room.join', err);
    }
  }, [
    activeIndex,
    activeWorkflow.id,
    appCollabCopy,
    authUser,
    openCloudWorkflow,
    requestCollabAuth,
    set,
    setAuthUser,
    setCollabRoomActive,
    setRequestedWorkflowId,
    t,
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
        set('bionodulo.collab.enabled', true);
        setCollabRoomActive(true);
        toast.success(appCollabCopy.toast.joined, { message: t('collab.cloudCollabOn', { defaultValue: 'Live collaboration is on.' }) });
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
      set('bionodulo.collab.enabled', true);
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
  }, [initialCollabTarget, activeIndex, appCollabCopy, openCloudWorkflow, set, setCloudInviteSessionAtom, setCollabRoomActive, setRequestedWorkflowId, t, updateWorkflow]);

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
    set('bionodulo.collab.enabled', false);
    setCollabRoomActive(false);
    setRequestedWorkflowId(null);
    setPendingCollabAction(null);
    clearCollabLinkParams();
    // Drop any cross-machine tunnel base so a subsequent LOCAL room routes its
    // collab REST/WS to loopback again (a joined tunnel is dead once we leave).
    setCollabRemoteBase(null);
    toast.info(appCollabCopy.toast.stopped, { message: appCollabCopy.toast.offlineModeRestored });
  }, [appCollabCopy, set, setCollabRoomActive, setRequestedWorkflowId]);

  const handleCollabAuthClose = useCallback(() => {
    if (pendingCollabAction && !authUser) {
      setPendingCollabAction(null);
      setCollabRoomActive(false);
      set('bionodulo.collab.enabled', false);
    }
    handleAuthClose();
  }, [authUser, handleAuthClose, pendingCollabAction, set, setCollabRoomActive]);

  const followPresenceUser = useCallback(async (sessionId: string | null) => {
    if (!sessionId) {
      setFollowingUserId(null);
      return;
    }
    const presence = livePresenceUsers.find(user => user.session_id === sessionId)
      ?? livePresenceUsers.find(user => user.user_id === sessionId);
    if (presence?.workflow_id) {
      const workflowName = workflowNames[presence.workflow_id] || appCollabCopy.workflowFallback(presence.workflow_id);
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
        requestAnimationFrame(() => {
          requestAnimationFrame(() => canvasRef.current?.fitView());
        });
      }
      const targetAwareness = collabActiveUsers.find(candidate => (
        candidate.user.sessionId === presence.session_id || candidate.user.id === presence.user_id
      ));
      if (targetAwareness?.viewport) {
        canvasRef.current?.setViewport(targetAwareness.viewport);
      }
    }
    setFollowingUserId(presence?.session_id ?? sessionId);
  }, [activeIndex, activeWorkflowId, addWorkflow, appCollabCopy, collabActiveUsers, fetchCollabSnapshot, livePresenceUsers, setActiveIndex, setWorkflow, workflows, workflowNames]);

  // Host prerequisite status
  const [hostStatus, setHostStatus] = useAtom(hostStatusAtom);
  const [dismissedHostStatus, setDismissedHostStatus] = useState<HostStatus | null>(null);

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

  const setLogs = useSetAtom(logsAtom);
  const cloudLogsKey = editorMode && (!cloudInviteSession || cloudInviteSession.member)
    ? cloudLogStorageKey(cloudConfig?.user?.id, cloudConfig?.team?.id)
    : null;
  const MAX_LOGS = 5000;
  const addLog = useCallback((entry: LogEntry) => {
    setLogs(prev => {
      const next = [...prev, entry];
      if (next.length > MAX_LOGS) next.splice(0, next.length - MAX_LOGS);
      return next;
    });
  }, []);
  const clearLogs = useCallback(() => {
    setLogs([]);
    if (cloudLogsKey) { try { localStorage.removeItem(cloudLogsKey); } catch { /* ignore */ } }
  }, [cloudLogsKey, setLogs]);

  // Cloud editor: the console logs live in volatile atom state, so a page
  // refresh wiped them. Persist a capped tail for an authenticated user/team.
  // The old unscoped cache has no provable owner and must never be restored.
  const logs = useAtomValue(logsAtom);
  useCloudLogStorage(editorMode, cloudLogsKey, logs, setLogs);
  useLayoutEffect(() => {
    setCloudNodeOutputs(editorMode && cloudConfig?.user?.id && cloudConfig.team?.id
      && (!cloudInviteSession || cloudInviteSession.member)
      ? deriveCloudNodeOutputs(runs, activeWorkflow, cloudConfig.team.id) : {});
  }, [runs, activeWorkflow, editorMode, cloudConfig?.user?.id, cloudConfig?.team?.id, cloudInviteSession, setCloudNodeOutputs]);

  // Remaining team credits, shown in the Cloud badge. Polled in the cloud editor
  // (same-origin cookie) AND in the locally-run app when signed into a cloud
  // account (cross-origin bearer; configureWebsiteApi set the absolute base).
  const [cloudCredits, setCloudCredits] = useState<number | null>(null);
  const creditsEligible = editorMode || (Boolean(authUser) && Boolean(cloudConfig?.accountUrl));
  useEffect(() => {
    if (!creditsEligible) return;
    let cancelled = false;
    const refresh = async () => {
      const credits = await getCloudCredits();
      if (!cancelled && credits) setCloudCredits(credits.remaining);
    };
    const stopPolling = startVisibilityAwarePolling(
      refresh,
      CLOUD_CREDITS_POLL_VISIBLE_MS,
      CLOUD_CREDITS_POLL_HIDDEN_MS,
    );
    return () => {
      cancelled = true;
      stopPolling();
    };
  }, [creditsEligible]);

  // Per-node run progress for inline canvas captions. Populated on node_start
  // events ({ current, total } parsed from the payload's "i/N" progress hint)
  // and cleared once the node finishes/errors so the caption only sits on
  // actively-running nodes.
  const setNodeRunProgress = useSetAtom(nodeRunProgressAtom);
  const recordNodeStart = useCallback((nodeId: string, progress: string | undefined) => {
    const [currentStr, totalStr] = String(progress || '').split('/');
    const current = Number.parseInt(currentStr, 10);
    const total = Number.parseInt(totalStr, 10);
    setNodeRunProgress(prev => ({
      ...prev,
      [nodeId]: {
        current: Number.isFinite(current) ? current : 0,
        total: Number.isFinite(total) ? total : 0,
        startedAt: Date.now(),
      },
    }));
  }, [setNodeRunProgress]);
  const clearNodeRunProgress = useCallback((nodeId: string) => {
    setNodeRunProgress(prev => {
      if (!Object.prototype.hasOwnProperty.call(prev, nodeId)) return prev;
      const next = { ...prev };
      delete next[nodeId];
      return next;
    });
  }, [setNodeRunProgress]);

  const updateNodeRunStatus = useCallback((runId: string, nodeId: string, status: NodeStatus['status'], error?: string) => {
    setRuns(prev => prev.map(run => {
      if (run.run_id !== runId) return run;
      const existing = run.node_statuses.find(node => node.node_id === nodeId);
      const nodeStatus = { ...existing, node_id: nodeId, status, ...(error ? { error } : {}) };
      return {
        ...run,
        node_statuses: existing
          ? run.node_statuses.map(node => node.node_id === nodeId ? nodeStatus : node)
          : [...run.node_statuses, nodeStatus],
      };
    }));
  }, [setRuns]);

  // Load queue and execution history from backend on startup. The cloud editor
  // has no local run queue/history (runs execute on Batch and are tracked in the
  // dashboard), so skip these polled endpoints entirely in editor mode.
  useEffect(() => {
    if (!hostFeaturesEnabled) return;
    Promise.all([
      apiGet<unknown>('/queue').catch(() => null),
      apiGet<unknown>('/history').catch(() => null),
    ]).then(([queueData, historyData]) => {
      const allRuns: RunRecord[] = [];
      const seen = new Set<string>();
      const validatedQueue = queueData ? safeValidateRunsList(queueData) : null;
      const validatedHistory = historyData ? safeValidateRunsList(historyData) : null;
      const queueRuns = validatedQueue?.ok ? validatedQueue.value : [];
      const historyRuns = validatedHistory?.ok ? validatedHistory.value : [];
      const toRunRecord = (h: typeof queueRuns[number]): RunRecord => ({
        run_id: h.run_id,
        status: h.status as RunRecord['status'],
        workflow_name: h.workflow_name || t('console.untitledWorkflow'),
        node_statuses: h.node_statuses as NodeStatus[],
        node_outputs: {},
        execution_plan: h.execution_plan,
        previews: h.previews as Record<string, string>,
        artifacts: h.artifacts as Record<string, string>,
        start_time: h.start_time,
        end_time: h.end_time,
        error: h.error,
      });

      // Queue items first (active runs)
      for (const h of queueRuns) {
        const run = toRunRecord(h);
        allRuns.push(run);
        seen.add(run.run_id);
      }

      // History items (completed runs)
      for (const h of historyRuns) {
        if (seen.has(h.run_id)) continue;
        const run = toRunRecord(h);
        allRuns.push(run);
        seen.add(run.run_id);
      }

      setRuns(allRuns);

      // Fetch logs for the most recent runs (queue + recent history)
      const runsToFetch = allRuns.slice(0, 10);
      for (const run of runsToFetch) {
        apiGet<{ logs?: Array<Record<string, unknown>>; run_id?: string }>(`/api/runs/${run.run_id}/logs`)
          .then((logData) => {
            if (!logData || !Array.isArray(logData.logs)) return;
            const newLogs: LogEntry[] = logData.logs.map(l => ({
              run_id: String(l.run_id || run.run_id),
              node_id: String(l.node_id || 'engine'),
              level: (l.level as LogEntry['level']) || 'info',
              message: String(l.message || ''),
              timestamp: String(l.timestamp || new Date().toISOString()),
            }));
            setLogs(prev => [...prev, ...newLogs]);
          })
          .catch(() => { /* ignore */ });
      }
    }).catch(() => { /* offline */ });
  }, [setRuns, addLog, setLogs, t, hostFeaturesEnabled]);

  // History and pending edits are invalidated before an owner/document can paint.
  const canvasRef = useRef<WorkflowCanvasRef>(null);
  const getHistoryViewport = useCallback(() => canvasRef.current?.getViewport(), []);
  const { queuePatch: queueHistoryPatch, pushHistory, commitPatch: commitHistoryPatch, isCurrent: isCurrentHistory, undo, redo } = useOwnedWorkflowHistory({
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

  const consoleVisible = useAtomValue(consoleVisibleAtom);
  const [measuredConsoleHeight, setMeasuredConsoleHeight] = useState(280);
  const [consoleStatusTarget, setConsoleStatusTarget] = useState<HTMLDivElement | null>(null);
  const [measuredConsoleChromeHeight, setMeasuredConsoleChromeHeight] = useState(0);
  const setConsoleVisible = useSetAtom(consoleVisibleAtom);
  const [runsDrawerOpen, setRunsDrawerOpen] = useState(false);
  const [railTab, setRailTabState] = useState<RailTab>(null);

  // Panel layout state — extracted to usePanelLayout.
  const {
    openPanelTabs,
    setOpenPanelTabs,
    panelWidths,
    setPanelWidth,
    floatingPanels,
    setFloatingPanel,
    toggleFloatingPanel,
    rightDockedPanels,
    toggleRightDocked,
  } = usePanelLayout();

  const setShowExport = useSetAtom(showExportAtom);
  const setShowImport = useSetAtom(showImportAtom);
  const setShowBulkParam = useSetAtom(showBulkParamAtom);
  const setShowDoctor = useSetAtom(showDoctorAtom);

  // App reads showAI for shell class; setter is passed to TopBar.
  const showAI = useAtomValue(showAIAtom);
  const setShowAI = useSetAtom(showAIAtom);
  const editorLayout = useResponsiveEditorLayout(
    { ai: showAI, runs: runsDrawerOpen, comments: showComments },
    { ai: setShowAI, runs: setRunsDrawerOpen, comments: setShowComments },
  );
  const reservedDrawerWidth = Math.min(editorLayout.width,
    (runsDrawerOpen ? 380 : 0) + (showAI ? editorLayout.aiWidth : 0) + (showComments ? 320 : 0));
  const fittedDockedPanels = fitDockedPanels(
    openPanelTabs.filter(tab => !isCenterMenuTab(tab) && !floatingPanels[tab]).map(tab => ({
      id: tab, width: panelWidths[tab] ?? 340, side: rightDockedPanels[tab] ? 'right' : 'left',
    })),
    editorLayout.width, reservedDrawerWidth,
  );
  const setShowBatchSheet = useSetAtom(showBatchSheetAtom);
  const setShowGettingStarted = useSetAtom(showGettingStartedAtom);
  const [showShortcuts, setShowShortcuts] = useAtom(showShortcutsAtom);
  const [dryRunPreview, setDryRunPreview] = useState(false);
  const [resumeCheckpoint, setResumeCheckpoint] = useState<{
    label: string;
    checkpoint: CheckpointRecord;
  } | null>(null);

  const isRunning = useAtomValue(isRunningAtom);
  const batchCount = useAtomValue(batchCountAtom);
  const setIsRunning = useSetAtom(isRunningAtom);
  // Viewport-per-workflow-tab: switching tabs restores the pan/zoom you left
  // them in instead of always re-fitting. Keyed by workflow id; survives a
  // page reload via localStorage.
  const VIEWPORT_STORE_KEY = 'bionodulo.viewport.byWorkflow';
  const viewportByWorkflowRef = useRef<Record<string, { x: number; y: number; scale: number }>>({});
  // Hydrate on first render only — refs don't trigger re-renders so this is
  // safe to do unconditionally per mount.
  const viewportHydratedRef = useRef(false);
  if (!viewportHydratedRef.current) {
    viewportHydratedRef.current = true;
    try {
      const raw = localStorage.getItem(VIEWPORT_STORE_KEY);
      if (raw) viewportByWorkflowRef.current = JSON.parse(raw);
    } catch { /* ignore */ }
  }
  const persistViewportStore = useCallback(() => {
    try { localStorage.setItem(VIEWPORT_STORE_KEY, JSON.stringify(viewportByWorkflowRef.current)); } catch { /* ignore */ }
  }, []);
  const focusMode = useAtomValue(focusModeAtom);
  const setFocusMode = useSetAtom(focusModeAtom);
  // Total pixel width of all panels currently docked to the RIGHT edge —
  // exposed as `--right-panel-inset` so .minimap / .canvas-controls slide
  // left to stay visible instead of being clipped by the panel.
  const rightPanelInset = reservedDrawerWidth + fittedDockedPanels.filter(panel => panel.side === 'right')
    .reduce((total, panel) => total + panel.width + 32, 0);
  const leftPanelInset = fittedDockedPanels.filter(panel => panel.side === 'left')
    .reduce((total, panel) => total + panel.width + 32, 0);
  const consoleOpen = consoleVisible || railTab === 'console';
  const consoleLayout = consolePanelLayout(consoleOpen, focusMode, editorLayout.width, leftPanelInset, rightPanelInset);
  const canvasChromeWidth = consoleLayout.width;
  const closeConsoleForPanel = useCallback(() => {
    setConsoleVisible(false);
    setRailTabState(current => current === 'console' ? null : current);
  }, [setConsoleVisible]);
  const handleOpenAI = useCallback(() => {
    activateConsolePanel(consoleLayout.exclusive, setShowAI, closeConsoleForPanel);
  }, [consoleLayout.exclusive, setShowAI, closeConsoleForPanel]);
  const handleToggleComments = useCallback(() => {
    activateConsolePanel(consoleLayout.exclusive, setShowComments, closeConsoleForPanel, true);
  }, [consoleLayout.exclusive, setShowComments, closeConsoleForPanel]);
  const toggleFocusMode = useCallback(() => {
    setFocusMode(prev => !prev);
  }, [setFocusMode]);
  const [dismissedReport, setDismissedReport] = useState<ResolveReport | null>(null);
  const [dirty, setDirty] = useState(false);
  const cloudUnsavedIds = useMemo(() => new Set(Object.keys(cloudSaveStates)), [cloudSaveStates]);
  const activeDirty = editorMode ? cloudUnsavedIds.has(activeWorkflow.id || '') : dirty;
  const hasUnsavedWorkflows = editorMode ? cloudUnsavedIds.size > 0 : dirty;

  const startPanelResize = useCallback((tab: OpenPanelTab, startClientX: number, startWidth: number, isRight = false) => {
    const sign = isRight ? -1 : 1;
    const onMove = (event: MouseEvent | TouchEvent) => {
      const clientX = 'touches' in event
        ? event.touches[0]?.clientX ?? startClientX
        : (event as MouseEvent).clientX;
      setPanelWidth(tab, startWidth + sign * (clientX - startClientX));
    };
    const onUp = () => {
      window.removeEventListener('mousemove', onMove);
      window.removeEventListener('mouseup', onUp);
      window.removeEventListener('touchmove', onMove);
      window.removeEventListener('touchend', onUp);
      window.removeEventListener('touchcancel', onUp);
    };
    window.addEventListener('mousemove', onMove);
    window.addEventListener('mouseup', onUp);
    window.addEventListener('touchmove', onMove, { passive: true });
    window.addEventListener('touchend', onUp);
    window.addEventListener('touchcancel', onUp);
  }, [setPanelWidth]);

  // Keyboard-driven panel resize so the separator can be focused and arrow-
  // keys nudge the width. Step is 16px (1× snap grid).
  const handlePanelResizeKey = useCallback((tab: OpenPanelTab, isRight: boolean, event: React.KeyboardEvent) => {
    const step = event.shiftKey ? 64 : 16;
    let delta: number;
    if (event.key === 'ArrowLeft') delta = isRight ? step : -step;
    else if (event.key === 'ArrowRight') delta = isRight ? -step : step;
    else if (event.key === 'Home') {
      event.preventDefault();
      setPanelWidth(tab, 280);
      return;
    } else if (event.key === 'End') {
      event.preventDefault();
      setPanelWidth(tab, 560);
      return;
    } else {
      return;
    }
    event.preventDefault();
    const current = panelWidths[tab] ?? 340;
    setPanelWidth(tab, current + delta);
  }, [panelWidths, setPanelWidth]);

  const [draggingPanelTab, setDraggingPanelTab] = useState<OpenPanelTab | null>(null);
  const [panelDropZone, setPanelDropZone] = useState<'left' | 'right' | null>(null);
  const startPanelDrag = useCallback((tab: OpenPanelTab, startClientX: number, startClientY: number, origin: { x: number; y: number }) => {
    setDraggingPanelTab(tab);
    document.body.classList.add('is-dragging-panel');
    const detectZone = (clientX: number): 'left' | 'right' | null => {
      // 80-pixel hot zones along each canvas edge act as dock targets.
      const width = window.innerWidth;
      if (clientX < 80) return 'left';
      if (clientX > width - 80) return 'right';
      return null;
    };
    const onMove = (event: MouseEvent) => {
      setFloatingPanel(tab, {
        x: origin.x + event.clientX - startClientX,
        y: origin.y + event.clientY - startClientY,
      });
      setPanelDropZone(detectZone(event.clientX));
    };
    const onUp = (event: MouseEvent) => {
      window.removeEventListener('mousemove', onMove);
      window.removeEventListener('mouseup', onUp);
      const zone = detectZone(event.clientX);
      setPanelDropZone(null);
      setDraggingPanelTab(null);
      document.body.classList.remove('is-dragging-panel');
      // Drop on an edge: snap-dock the panel to that side and clear the
      // float position so it goes back into the docked stack.
      if (zone) {
        setFloatingPanel(tab, null);
        if (zone === 'right' && !rightDockedPanels[tab]) {
          toggleRightDocked(tab);
        } else if (zone === 'left' && rightDockedPanels[tab]) {
          toggleRightDocked(tab);
        }
      }
    };
    window.addEventListener('mousemove', onMove);
    window.addEventListener('mouseup', onUp);
  }, [setFloatingPanel, rightDockedPanels, toggleRightDocked]);

  const setRailTab = useCallback((next: RailTab | ((prev: RailTab) => RailTab)) => {
    const intended = typeof next === 'function' ? next(railTab) : next;
    if (intended && intended !== 'console' && consoleHidesRailPanel(consoleLayout.exclusive, consoleOpen, focusMode, Boolean(floatingPanels[intended]))) {
      setConsoleVisible(false);
    }
    setRailTabState(prev => {
      const resolved = typeof next === 'function' ? next(prev) : next;
      if (resolved && resolved !== 'console') {
        setOpenPanelTabs(current => {
          const tab = resolved as OpenPanelTab;
          const withoutCenterMenus = current.filter(item => !isCenterMenuTab(item));
          return [...withoutCenterMenus.filter(item => item !== tab), tab];
        });
      } else if (resolved === null && prev && prev !== 'console') {
        setOpenPanelTabs(current => current.filter(tab => tab !== prev));
      } else if (resolved === 'console') {
        setConsoleVisible(true);
      }
      return resolved;
    });
  }, [consoleLayout.exclusive, consoleOpen, focusMode, floatingPanels, railTab, setConsoleVisible]);

  // WebSocket connection for real-time logs. The cloud editor (editorMode) has
  // no such socket — it's served statically and the Lambda can't hold a WS — so
  // we pass null to avoid an endless failed-reconnect loop against /build/ws.
  const wsUrl = useMemo(() => {
    if (!hostFeaturesEnabled) return null;
    const token = getToken();
    const params = token ? `?token=${encodeURIComponent(token)}` : '';
    return appWebSocketUrl('/ws', params);
  }, [authUser?.id, hostFeaturesEnabled]);
  const { onMessage } = useWebSocket(wsUrl);

  useWorkflowMessages({
    onMessage,
    addLog,
    runs,
    updateRun,
    setRuns,
    updateNodeRunStatus,
    recordNodeStart,
    clearNodeRunProgress,
  });

  // Getting Started modal visibility
  useEffect(() => {
    const dismissed = getBool('bionodulo.getting_started.dismissed');
    const showOnStartup = getBool('bionodulo.getting_started.show_on_startup');
    if (!dismissed && showOnStartup) {
      // Small delay so the app shell renders first
      const t = setTimeout(() => setShowGettingStarted(true), 400);
      return () => clearTimeout(t);
    }
  }, [getBool]);

  // Listen for custom event from Getting Started modal to open help.
  // Help is now the docs site — deep-link the old page id into it.
  useEffect(() => {
    const handler = (e: Event) => {
      const detail = (e as CustomEvent).detail;
      openDocs(typeof detail === 'string' ? detail : null);
    };
    window.addEventListener('bionodulo:open-help', handler);
    return () => window.removeEventListener('bionodulo:open-help', handler);
  }, []);

  const queuedRuns = useMemo(
    () => runs.filter(r => r.status === 'pending' || r.status === 'running'),
    [runs],
  );
  const queueCount = queuedRuns.length;

  // Friendly name lookup for log lines: prefer the user-set node title, fall
  // back to the type. Built from every node across every open workflow tab so
  // logs from a historic run still resolve names from whichever tab still has
  // the source node loaded.
  const nodeIdToNameMap = useMemo(() => {
    const map = new Map<string, string>();
    for (const wf of workflows) {
      for (const node of wf.nodes || []) {
        const name = (node.ui?.title && node.ui.title.trim()) || node.type;
        if (node.id && name) map.set(node.id, name);
      }
    }
    return map;
  }, [workflows]);

  const autoSaveSetting = String(get('bionodulo.autoSave') || 'off');
  const cacheEnabled = getBool('bionodulo.cacheEnabled');
  const hpcEnabled = getBool('bionodulo.hpc.enabled');
  const hpcBackend = ((get('bionodulo.hpc.backend') as string) || 'slurm') as HPCConfig['backend'];
  const hpcPartition = (get('bionodulo.hpc.partition') as string) || '';
  const hpcAccount = (get('bionodulo.hpc.account') as string) || '';
  const hpcModulesSetting = get('bionodulo.hpc.modules') as string[] | undefined;
  const hpcModulesKey = JSON.stringify(hpcModulesSetting ?? EMPTY_STRING_ARRAY);
  const hpcModules = useMemo(
    () => (Array.isArray(hpcModulesSetting) ? hpcModulesSetting : EMPTY_STRING_ARRAY),
    [hpcModulesKey],
  );
  const hpcContainer = (get('bionodulo.hpc.container') as string) || '';
  const hpcWalltime = (get('bionodulo.hpc.walltime') as string) || '01:00:00';
  const hpcCpusPerTask = (get('bionodulo.hpc.cpus_per_task') as number) || 4;
  const hpcMemPerCpu = (get('bionodulo.hpc.mem_per_cpu') as string) || '4G';
  const hpcConfig: HPCConfig = useMemo(() => ({
    enabled: hpcEnabled,
    backend: hpcBackend,
    partition: hpcPartition,
    account: hpcAccount,
    modules: hpcModules,
    container: hpcContainer,
    walltime: hpcWalltime,
    cpus_per_task: hpcCpusPerTask,
    mem_per_cpu: hpcMemPerCpu,
  }), [
    hpcAccount,
    hpcBackend,
    hpcContainer,
    hpcCpusPerTask,
    hpcEnabled,
    hpcMemPerCpu,
    hpcModules,
    hpcPartition,
    hpcWalltime,
  ]);

  // HPC status polling — extracted to useHPC.
  const { hpcStatus } = useHPC({
    hpcEnabled,
    hpcBackend,
    hpcPartition,
  });

  const updateActive = useCallback((partial: Partial<Workflow>) => {
    updateWorkflow(activeIndex, partial);
  }, [activeIndex, updateWorkflow]);

  const handleNodesChange = useCallback((nodes: WorkflowNode[]) => {
    if (!queueHistoryPatch({ nodes })) return;
    if (bridgeRef.current) {
      bridgeRef.current.onNodesChanged(nodes);
    }
    setDirty(true);
    updateActive({ nodes });
    // Auto-clear error overlays for any node whose params changed. Compare
    // against the previous active workflow so dismissals only fire on real
    // edits (not on selection/UI churn).
    const previousById = new Map(activeWorkflowRef.current.nodes.map(n => [n.id, n]));
    setDismissedErrorNodeIds(prev => {
      let next = prev;
      for (const node of nodes) {
        const previous = previousById.get(node.id);
        if (!previous) continue;
        if (previous.params === node.params) continue;
        if (JSON.stringify(previous.params) === JSON.stringify(node.params)) continue;
        if (!next.has(node.id)) {
          if (next === prev) next = new Set(prev);
          next.add(node.id);
        }
      }
      return next;
    });
  }, [updateActive, queueHistoryPatch]);

  const handleEdgesChange = useCallback((edges: Workflow['edges']) => {
    if (!queueHistoryPatch({ edges })) return;
    if (bridgeRef.current) {
      bridgeRef.current.onEdgesChanged(edges);
    }
    setDirty(true);
    updateActive({ edges });
  }, [updateActive, queueHistoryPatch]);

  // Media paste: pasting a clipboard image / audio / generic file blob
  // (Ctrl+V outside any text input) uploads it to the workspace and spawns
  // an input_file node wired to the new path.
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
          const baseX = 200 + Math.random() * 40;
          const baseY = 200 + i * 120;
          const newNode: WorkflowNode = {
            id: `${meta.id}_${Date.now()}_${i}`,
            type: meta.id,
            position: [baseX, baseY],
            params: { ...defaultsFor(meta), file: data.path },
            node_info: meta,
            ui: { title: data.original_name || meta.display_name },
          };
          handleNodesChange([...activeWorkflowRef.current.nodes, newNode]);
          pushHistory();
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
  }, [appFileActionCopy, handleNodesChange, objectInfo, pushHistory]);

  // Cloud runs execute on dispatch workers; their progress is reported by the worker
  // to the website DB. Poll the run snapshot and stream newly-appended log lines
  // into the editor console so the user sees dependency install + node progress
  // without leaving the editor. (SSE can't bridge the worker callbacks to the
  // browser without Redis, so we poll the persisted snapshot.)
  const cloudRunPollers = useRef(new Map<string, () => void>());
  // Full graph evidence is held only for runs submitted by this editor session.
  // Restored immutable metadata has a name/plan, but cannot prove current params.
  const cloudRunCanvasSources = useRef(new Map<string, string>());
  const cloudRunReconcileTimers = useRef(new Set<ReturnType<typeof setTimeout>>());
  const cloudRunPollGeneration = useRef(0);
  const restoredCloudRunScope = useRef<string | null>(null);
  const clearCloudRunScope = useCallback(() => {
    restoredCloudRunScope.current = null;
    setRuns(previous => previous.filter(run => run.options?.cloud !== true));
  }, [setRuns]);
  useCloudScopeReset(editorMode ? cloudLogsKey : undefined, clearCloudRunScope);
  useLayoutEffect(() => {
    const pollers = cloudRunPollers.current;
    const canvasSources = cloudRunCanvasSources.current;
    const reconcileTimers = cloudRunReconcileTimers.current;
    return () => {
      cloudRunPollGeneration.current += 1;
      for (const stop of pollers.values()) stop();
      pollers.clear();
      canvasSources.clear();
      for (const timer of reconcileTimers) clearTimeout(timer);
      reconcileTimers.clear();
    };
  }, [cloudLogsKey, editorMode]);

  const pollCloudRun = useCallback((runId: string, context: Partial<Pick<RunRecord, 'workflow_id' | 'workflow_name' | 'execution_plan' | 'start_time'>> = {}) => {
    if (!runId || cloudRunPollers.current.has(runId)) return;
    setLogs(previous => previous.filter(entry => entry.run_id !== runId));
    const generation = cloudRunPollGeneration.current;
    let workflowId = context.workflow_id;
    let observedStatuses = deriveCloudNodeStatuses('');
    const lineRe = /^\[.*?\]\s+(\w+):\s+([\s\S]*)$/;
    let lastLen = 0;
    let stopped = false;
    let stopPolling: (() => void) | null = null;
    const pollingController = new AbortController();
    // Empty logs only establish that no worker progress was received. They
    // cannot prove a VM is provisioning or that a stalled run has failed.
    let submittedAt = context.start_time ? Date.parse(context.start_time) || Date.now() : Date.now();
    let announcedProvisioning = false;
    let lastHeartbeatAt = 0;
    let consecutiveFailures = 0;
    let unavailableAnnounced = false;
    let startupDelayAnnounced = false;
    let lastSuccessfulCheckAt: string | undefined;
    const formatElapsed = () => {
      const seconds = Math.max(0, Math.round((Date.now() - submittedAt) / 1000));
      return seconds < 60 ? `${seconds}s` : `${Math.floor(seconds / 60)}m ${seconds % 60}s`;
    };
    const lifecycleLog = (message: string, level: 'info' | 'warn' = 'info') => {
      addLog({
        run_id: runId,
        node_id: 'cloud',
        level,
        message,
        timestamp: new Date().toISOString(),
      });
    };
    const tick = async () => {
      if (stopped) return;
      let snap: Awaited<ReturnType<typeof getCloudRunForPolling>>;
      try {
        snap = await getCloudRunForPolling(runId, pollingController.signal);
      } catch {
        if (stopped || generation !== cloudRunPollGeneration.current) return;
        consecutiveFailures += 1;
        if (consecutiveFailures >= 3) {
          const message = t('console.actions.cloudStatusUnavailable', {
            defaultValue: 'Cloud status updates are unavailable after repeated checks. The run status is unconfirmed; we will keep checking. Avoid starting a duplicate run.',
          });
          updateRun(runId, { cloud_monitoring_warning: {
            kind: 'updates-unavailable', message, last_successful_check_at: lastSuccessfulCheckAt,
          } });
          if (!unavailableAnnounced) lifecycleLog(message, 'warn');
          unavailableAnnounced = true;
        }
        return;
      }
      if (stopped || generation !== cloudRunPollGeneration.current) return;
      if (snap) {
        const recovered = unavailableAnnounced;
        consecutiveFailures = 0;
        unavailableAnnounced = false;
        lastSuccessfulCheckAt = new Date().toISOString();
        const serverCreatedAt = snap.createdAt ? Date.parse(snap.createdAt) : NaN;
        if (Number.isFinite(serverCreatedAt)) submittedAt = serverCreatedAt;
        workflowId = snap.workflowId || workflowId;
        const hasLogs = typeof snap.logs === 'string' && snap.logs.trim().length > 0;
        const delayedStartup = snap.status === 'queued' && !hasLogs && Date.now() - submittedAt >= 10 * 60_000;
        if (recovered) lifecycleLog(t('console.actions.cloudStatusRecovered', {
          defaultValue: 'Cloud status updates have resumed. Latest server status: {{status}}.', status: snap.status,
        }));
        if (delayedStartup) {
          const message = t('console.actions.cloudStartupDelayed', {
            defaultValue: 'Cloud startup has exceeded 10 minutes without a worker progress update. Last confirmed status: Queued. We are still checking; avoid starting a duplicate run.',
          });
          updateRun(runId, { cloud_monitoring_warning: {
            kind: 'startup-delayed', message, last_successful_check_at: lastSuccessfulCheckAt,
          } });
          if (!startupDelayAnnounced) lifecycleLog(message, 'warn');
          startupDelayAnnounced = true;
        } else {
          updateRun(runId, { cloud_monitoring_warning: undefined });
        }
        if (!hasLogs && !isTerminalCloudStatus(snap.status) && !delayedStartup) {
          if (!announcedProvisioning) {
            announcedProvisioning = true;
            lastHeartbeatAt = Date.now();
            lifecycleLog(t('console.actions.cloudRunAwaitingProgress', {
              defaultValue: 'Cloud run accepted. Waiting for the first worker progress update; startup can take several minutes.',
            }));
          } else if (Date.now() - lastHeartbeatAt >= 30_000) {
            lastHeartbeatAt = Date.now();
            lifecycleLog(t('console.actions.cloudRunAwaitingProgressWait', {
              defaultValue: 'Waiting for the first cloud worker progress update… ({{elapsed}} elapsed)',
              elapsed: formatElapsed(),
            }));
          }
        }
        if (typeof snap.logs === 'string' && snap.logs.length > lastLen) {
          if (lastLen === 0) {
            lifecycleLog(t('console.actions.cloudRunStreaming', {
              defaultValue: 'Cloud runner is up — streaming live progress.',
            }));
          }
          const fresh = snap.logs.slice(lastLen);
          lastLen = snap.logs.length;
          for (const raw of fresh.split('\n')) {
            const line = raw.trim();
            if (!line) continue;
            const m = lineRe.exec(line);
            const lvl = (m?.[1] || 'INFO').toUpperCase();
            const body = m ? m[2] : line;
            const taggedNode = nodeIdFromTag(body);
            addLog({
              run_id: runId,
              node_id: taggedNode || 'cloud',
              level: lvl === 'ERROR' ? 'error' : lvl === 'WARN' || lvl === 'WARNING' ? 'warn' : 'info',
              message: stripNodeTag(body),
              timestamp: new Date().toISOString(),
            });
          }
        }
        // Drive the runs drawer + canvas node coloring from the accumulated log
        // blob (the only durable per-node record the snapshot carries).
        const mappedStatus = mapCloudRunStatus(snap.status);
        const derived = deriveCloudNodeStatuses(typeof snap.logs === 'string' ? snap.logs : '', observedStatuses);
        observedStatuses = derived;
        const immutableContext = snap.workflowContext ?? null;
        const executionPlan = immutableContext?.executionNodeIds ?? [...derived.keys()];
        updateRun(runId, {
          status: mappedStatus,
          execution_plan: executionPlan,
          cloud_workflow_context: immutableContext,
          node_statuses: buildCloudNodeStatuses(
            executionPlan,
            derived,
            mappedStatus,
            snap.errorMessage,
            immutableContext?.executionNodeIds !== null && immutableContext?.executionNodeIds !== undefined,
          ),
          error: snap.errorMessage || undefined,
          ...(workflowId ? { workflow_id: workflowId } : {}),
          ...(immutableContext?.workflowName || context.workflow_name
            ? { workflow_name: immutableContext?.workflowName || context.workflow_name } : {}),
          ...(isTerminalCloudStatus(snap.status) ? { end_time: snap.completedAt || new Date().toISOString() } : {}),
          ...(snap.creditsUsed !== null ? { credits_used: snap.creditsUsed } : {}),
          ...(snap.durationMs !== null ? { duration_ms: snap.durationMs } : {}),
        });
        if (isTerminalCloudStatus(snap.status)) {
          stopped = true;
          stopPolling?.();
          cloudRunPollers.current.delete(runId);
          if (snap.status === 'completed') {
            try {
              const result = await callWebsite<{ outputs: import('./types').CloudRunOutput[] }>(`/runs/${encodeURIComponent(runId)}/outputs`);
              if (generation !== cloudRunPollGeneration.current) return;
              updateRun(runId, { cloud_outputs: result.outputs });
              // The executed ROCrate workflow is immutable committed evidence;
              // today's saved workflow cannot establish historical sink edges.
              const graphOutput = cloudConfig?.team?.id
                ? cloudExecutedGraphOutput(result.outputs, cloudConfig.team.id, runId, executionPlan) : undefined;
              if (graphOutput && cloudConfig?.team?.id) {
                try {
                  const graphBytes = await getCloudOutputPreview(runId, graphOutput.key, new AbortController().signal, cloudConfig.team.id);
                  const graph = parseCloudPreviewGraph(JSON.parse(await graphBytes.text()));
                  if (generation === cloudRunPollGeneration.current && graph) updateRun(runId, { cloud_preview_graph: graph });
                } catch { /* producer outputs remain available without a sink map */ }
              }
            } catch (error) {
              addLog({ run_id: runId, node_id: 'cloud', level: 'warn', message: 'Run completed, but output verification is not available yet. Refresh the cloud files view to retry.',
                detail: error instanceof Error ? error.message : String(error), timestamp: new Date().toISOString() });
            }
          }
          // Put the failure reason IN the message line. A bare "Cloud run
          // failed." with the cause tucked into the collapsible detail read
          // as informationless ("Cloud run Failed, theres not much info"),
          // and a run can die before its first log line (e.g. the worker's
          // release-attestation refusal), leaving nothing else to show.
          const failureMessage = snap.errorMessage
            ? t('console.actions.cloudRunEndedWithError', {
                defaultValue: `Cloud run ${snap.status}: ${snap.errorMessage}`,
                status: snap.status,
                error: snap.errorMessage,
              })
            : t('console.actions.cloudRunEnded', { defaultValue: `Cloud run ${snap.status}.`, status: snap.status });
          addLog({
            run_id: runId,
            node_id: 'cloud',
            level: snap.status === 'completed' ? 'info' : 'error',
            message: snap.status === 'completed'
              ? t('console.actions.cloudRunCompleted', { defaultValue: 'Cloud run completed.' })
              : failureMessage,
            detail: snap.errorMessage || undefined,
            timestamp: new Date().toISOString(),
          });
          return;
        }
      }
    };
    cloudRunPollers.current.set(runId, () => { stopped = true; pollingController.abort(); stopPolling?.(); });
    stopPolling = startVisibilityAwarePolling(
      tick,
      CLOUD_RUN_POLL_VISIBLE_MS,
      CLOUD_RUN_POLL_HIDDEN_MS,
    );
  }, [addLog, updateRun, setLogs, t, cloudConfig?.team?.id]);

  const cloudPreviewHydrations = useRef(new Set<string>());
  useEffect(() => {
    if (!editorMode || !cloudConfig?.user?.id || !cloudConfig.team?.id
      || (cloudInviteSession && !cloudInviteSession.member)) return;
    const run = latestCloudRunForWorkflow(runs, activeWorkflow.id);
    if (!run || run.status !== 'completed' || run.cloud_outputs !== undefined) return;
    const key = `${cloudRunPollGeneration.current}:${run.run_id}`;
    if (cloudPreviewHydrations.current.has(key)) return;
    cloudPreviewHydrations.current.add(key);
    // Fetch only the selected workflow's latest completed run after reload;
    // bounded summary restoration does not eagerly download all run histories.
    pollCloudRun(run.run_id, { workflow_id: run.workflow_id, workflow_name: run.workflow_name, start_time: run.start_time });
  }, [runs, activeWorkflow.id, editorMode, cloudConfig?.user?.id, cloudConfig?.team?.id, cloudInviteSession, pollCloudRun]);

  const registerCloudRunSummaries = useCallback((summaries: CloudRunSummary[]) => {
    // Registration prepends new records; reverse newest-first API results so
    // recent history remains at the top of the drawer after reload.
    for (const summary of [...summaries].reverse()) {
      const restored: RunRecord = {
        run_id: summary.id, workflow_id: summary.workflowId || undefined,
        // An empty incoming name preserves a genuinely captured name, or
        // registers a stable Cloud run <id> label for unknown legacy names.
        workflow_name: summary.workflowName || '',
        status: mapCloudRunStatus(summary.status), execution_plan: [], node_statuses: [],
        node_outputs: {}, previews: {}, artifacts: {}, options: { cloud: true },
        start_time: summary.startedAt || summary.createdAt || undefined,
        end_time: summary.completedAt || undefined,
        credits_used: summary.creditsUsed ?? undefined, duration_ms: summary.durationMs ?? undefined,
      };
      addRun(restored);
      if (!isTerminalCloudStatus(summary.status)) {
        pollCloudRun(summary.id, {
          workflow_id: restored.workflow_id, workflow_name: restored.workflow_name,
          start_time: restored.start_time,
        });
      }
    }
  }, [addRun, pollCloudRun]);

  const reconcileCloudRunSubmission = useCallback(() => {
    if (!cloudConfig?.user?.id || !cloudConfig.team?.id
      || (cloudInviteSession && !cloudInviteSession.member)) return;
    const generation = cloudRunPollGeneration.current;
    for (const timer of cloudRunReconcileTimers.current) clearTimeout(timer);
    cloudRunReconcileTimers.current.clear();
    // A timed-out request can finish on the server later. Reconcile bounded
    // metadata without guessing an ID from a mutable name or submitting again.
    for (const delay of [0, 15_000, 60_000, 120_000]) {
      const timer = setTimeout(() => {
        cloudRunReconcileTimers.current.delete(timer);
        void listCloudRunSummaries().then(summaries => {
          if (generation === cloudRunPollGeneration.current) registerCloudRunSummaries(summaries);
        }).catch(error => logError('cloud.runs.reconcile', error));
      }, delay);
      cloudRunReconcileTimers.current.add(timer);
    }
    setRunsDrawerOpen(true);
  }, [cloudConfig?.user?.id, cloudConfig?.team?.id, cloudInviteSession, registerCloudRunSummaries]);

  useEffect(() => {
    if (getMcpRuntime() || !editorMode || !cloudConfig?.user?.id || !cloudConfig.team?.id
      || (cloudInviteSession && !cloudInviteSession.member)) return;
    const scope = `${cloudConfig.user.id}:${cloudConfig.team.id}`;
    if (restoredCloudRunScope.current && restoredCloudRunScope.current !== scope) {
      setRuns(previous => previous.filter(run => run.options?.cloud !== true));
    }
    restoredCloudRunScope.current = scope;
    let cancelled = false;
    void listCloudRunSummaries().then(summaries => {
      if (cancelled) return;
      registerCloudRunSummaries(summaries);
    }).catch(error => { if (!cancelled) logError('cloud.runs.restore', error); });
    return () => { cancelled = true; };
  }, [editorMode, cloudConfig?.user?.id, cloudConfig?.team?.id, cloudInviteSession, registerCloudRunSummaries, setRuns, setLogs]);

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
          if (Object.keys(hostSaveStates.current).length) throw new Error('Save your pending cloud edits before switching teams. Your draft was preserved.');
          setCloudRuntimeConfig(await mcp.selectTeam(context.team_id));
          setRequestedWorkflowId(context.workflow_id || null);
          if (context.run_id) setHostRun({ id: context.run_id, workflowId: context.workflow_id });
          return;
        }
        if (context.workflow_id && !await openCloudWorkflow(context.workflow_id)) {
          throw new Error('The requested workflow could not be opened.');
        }
        if (context.run_id) setHostRun({ id: context.run_id, workflowId: context.workflow_id });
      })().catch(error => toast.error('Could not open the host request', { message: error instanceof Error ? error.message : String(error) }));
    });
  }, [mcp, cloudRestored, openCloudWorkflow, setCloudRuntimeConfig, setRequestedWorkflowId]);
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
    void getCloudRun(hostRun.id).then(snapshot => {
      if (!snapshot) { monitoredHostRuns.current.delete(hostRun.id); toast.error('Could not load cloud run'); return; }
      if (snapshot.workflowId && snapshot.workflowId !== activeWorkflow.id) {
        monitoredHostRuns.current.delete(hostRun.id);
        void openCloudWorkflow(snapshot.workflowId).then(opened => {
          if (!opened) throw new Error('The requested workflow could not be opened.');
          setHostRun({ id: hostRun.id, workflowId: snapshot.workflowId! });
        })
          .catch(error => toast.error('Could not open the run workflow', { message: String(error) }));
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
      setConsoleVisible(true);
      setRunsDrawerOpen(true);
      pollCloudRun(hostRun.id, { workflow_id: snapshot.workflowId || hostRun.workflowId, workflow_name: workflowName });
    });
  }, [hostRun, activeWorkflow, addRun, pollCloudRun, setConsoleVisible, openCloudWorkflow]);

  const stageCloudRunInputs = useCallback(async (
    workflow: Workflow,
    parameterOverrides: Record<string, unknown>,
  ): Promise<CloudRunInputs | undefined> => {
    const localArtifacts = collectLocalInputArtifacts(
      workflow,
      parameterOverrides,
      objectInfo,
      { includeCloudUploads: editorMode },
    );
    if (localArtifacts.length === 0) return undefined;

    if (editorMode) {
      const uploadArtifacts = localArtifacts.filter(artifact => !isCuratedTemplateInputArtifact(artifact));
      if (uploadArtifacts.length === 0) return undefined;
      const cloudFiles = await listCloudFiles();
      const available = new Set(cloudFiles.filter(file => !record(file).verificationPending
        && file.key.startsWith('uploads/')).map(file => file.key));
      const artifacts: NonNullable<CloudRunInputs['artifacts']> = {};
      for (const artifact of uploadArtifacts) {
        if (!available.has(artifact.path)) throw new Error(`Cloud input ${baseName(artifact.path)} is not a verified upload. Upload it in Workspace and drag it onto the canvas before running.`);
        artifacts[artifact.path] = { uploadKey: artifact.path, kind: artifact.kind };
      }
      return { artifacts };
    }

    const sizes = await Promise.all(localArtifacts.map(async artifact => ({
      ...artifact,
      size: artifact.kind === 'directory'
        ? await localDirectorySize(artifact.path)
        : await localFileSize(artifact.path),
    })));
    const big = sizes.filter(artifact => artifact.size >= 50 * 1024 * 1024);
    if (big.length > 0) {
      const ok = await confirmDialog(t('console.actions.cloudLargeFilesConfirm', {
        defaultValue: 'Files over 50 MB will be uploaded to the cloud before running the workflow. Continue?',
      }));
      if (!ok) throw new Error('Cloud input upload was cancelled.');
    }

    const artifactKeys: NonNullable<CloudRunInputs['artifacts']> = {};
    for (const { path, kind } of sizes) {
      const key = await (
        kind === 'directory'
          ? uploadWorkspaceDirectoryToCloud(path, baseName(path))
          : uploadWorkspaceFileToCloud(path, baseName(path))
      ).catch(() => null);
      if (!key) throw new Error(`Cloud upload failed for ${baseName(path)}`);
      artifactKeys[path] = { uploadKey: key, kind };
    }
    return { artifacts: artifactKeys };
  }, [objectInfo, t, editorMode]);

  const handleRun = useCallback(async () => {
    setIsRunning(true);
    // On Windows this run happens inside the private WSL2 distribution. Local
    // is the default there, so this only points out that the cloud exists --
    // once, dismissibly, and without delaying the run.
    void maybeSuggestCloud(() => {
      // Defined below in this component; only ever called from the toast, long
      // after both callbacks exist.
      void handleRunOnCloud();
    });
    logTelemetry('workflow.run.start', {
      workflow: activeWorkflow.name,
      nodes: activeWorkflow.nodes?.length ?? 0,
      batch: batchCount,
      cacheEnabled,
    });
    // Set once a run exists server-side. Anything that throws after this point
    // did NOT fail the run, and must not be reported as though it did.
    let runSubmitted = false;
    try {
      const v = await validate(activeWorkflow);
      if (v && v.valid === false && Array.isArray(v.errors) && v.errors.length > 0) {
        // Try to extract a node id from the first error so the "Jump" action
        // can centre the canvas on it. Errors are free-form strings, so we
        // match any token that exists in the current workflow's node ids.
        const firstError = String(v.errors[0]);
        const nodeIds = new Set(activeWorkflow.nodes.map(n => n.id));
        const tokens = firstError.match(/[A-Za-z0-9_-]+/g) || [];
        const targetId = tokens.find(token => nodeIds.has(token));
        toast.error(t('console.actions.validationFailed', { count: v.errors.length }), {
          message: firstError,
          actions: targetId
            ? [{ label: t('console.actions.jumpToNode'), onClick: () => canvasRef.current?.focusNode(targetId), dismiss: true }]
            : undefined,
        });
        setIsRunning(false);
        return;
      }
      const parameterOverrides = await promptWorkflowRunParameters(activeWorkflow.parameters, promptDialog, {
        title: t('parameters.runPromptTitle'),
        message: parameter => (
          parameter.description
            ? `${parameter.name} (${parameter.type}) — ${parameter.description}`
            : `${parameter.name} (${parameter.type})`
        ),
        confirmLabel: t('parameters.runPromptConfirm'),
        cancelLabel: t('parameters.runPromptCancel'),
      });
      if (parameterOverrides === null) {
        setIsRunning(false);
        return;
      }
      // Cloud editor: do NOT gate on dependency install here. The shared
      // editor backend is pixi-less by design (editor mode never executes
      // workflows), so an install job there always dies with "pixi executable
      // not found" — and it is unnecessary: the website's submit preflight
      // validates the graph and solves + publishes the environment lock on
      // the dispatch host before anything is provisioned. An unsatisfiable
      // environment comes back as a 422 from submit with the reason.
      // Desktop: the MissingDependenciesBanner is always shown when deps are
      // missing; the user installs explicitly via that banner, and Run should
      // fail fast rather than silently installing in the background.
      if (!editorMode) {
        const report = await resolve(activeWorkflow);
        if (!report || !(report.execution_ready ?? report.env_ready)) {
          toast.error(t('resolveReport.bannerTitle'), {
            message: report
              ? report.summary || t('resolveReport.bannerBody')
              : t('resolveReport.checkFailed'),
          });
          setConsoleVisible(true);
          setRailTab('console');
          setIsRunning(false);
          return;
        }
      }
      const inputs = editorMode && !dryRunPreview
        ? await stageCloudRunInputs(activeWorkflow, parameterOverrides)
        : undefined;
      const count = dryRunPreview ? 1 : Math.max(1, Math.min(99, batchCount));
      for (let index = 0; index < count; index += 1) {
        const workflowFallbackName = activeWorkflow.name || t('common.untitled');
        const batchName = count > 1
          ? `${workflowFallbackName} (${index + 1}/${count})`
          : workflowFallbackName;
        const result = await submitRun(activeWorkflow, {
          no_cache: !cacheEnabled,
          name: batchName,
          parameters: parameterOverrides,
          dry_run: dryRunPreview,
          resume_checkpoint: resumeCheckpoint?.checkpoint,
          compute: specToRunBody(computeSpec),
          inputs,
        });
        // The run now exists server-side. A dry run does not count: nothing was
        // queued, so a later throw genuinely means the request failed.
        if (!dryRunPreview && result.status !== 'dry_run') runSubmitted = true;
        if (dryRunPreview || result.status === 'dry_run') {
          const preview = result as RunRecord & {
            execution_order?: string[];
            nodes?: Record<string, unknown>;
            resume_checkpoint?: unknown;
            workflow_parameters?: Record<string, unknown>;
          };
          const executionOrder = Array.isArray(preview.execution_order)
            ? preview.execution_order
            : (Array.isArray(preview.execution_plan) ? preview.execution_plan : []);
          addLog({
            run_id: result.run_id,
            node_id: 'engine',
            level: 'info',
            message: t('console.actions.dryRunPreviewLog', {
              count: executionOrder.length,
              nodeWord: t(executionOrder.length === 1 ? 'console.nodesCount' : 'console.nodesCount_plural', {
                count: executionOrder.length,
              }),
              plannedWord: t(executionOrder.length === 1
                ? 'console.actions.dryRunPreviewPlannedOne'
                : 'console.actions.dryRunPreviewPlannedMany'),
            }),
            detail: JSON.stringify(redactSecrets({
              execution_order: executionOrder,
              nodes: preview.nodes ?? {},
              workflow_parameters: preview.workflow_parameters ?? {},
              resume_checkpoint: preview.resume_checkpoint ?? null,
            }), null, 2),
            timestamp: new Date().toISOString(),
          });
          setConsoleVisible(true);
          setRailTab('console');
          continue;
        }
        // Cloud editor: the run was submitted to the cloud dispatch runner and is
        // tracked in the dashboard, not as a local in-app run.
        const cloudResult = result as RunRecord & { cloud?: boolean; dashboard_url?: string };
        if (cloudResult.cloud) {
          addLog({
            run_id: result.run_id || 'cloud',
            node_id: 'engine',
            level: 'info',
            message: t('console.actions.cloudRunSubmitted', {
              defaultValue: 'Run submitted to the cloud — streaming progress below.',
            }),
            detail: cloudResult.dashboard_url || '',
            timestamp: new Date().toISOString(),
          });
          setConsoleVisible(true);
          setRailTab('console');
          // Register the cloud run in the drawer so it shows status + drives
          // canvas node coloring, then stream the worker's progress (dependency
          // install + node logs) into both the console and node statuses by
          // polling the run snapshot until it reaches a terminal state.
          if (result.run_id) {
            cloudRunCanvasSources.current.set(result.run_id, cloudRunWorkflowKey(activeWorkflow));
            addRun({
              run_id: result.run_id,
              workflow_id: activeWorkflow.id,
              status: 'pending',
              workflow_name: result.workflow_name || batchName,
              node_statuses: [],
              node_outputs: {},
              execution_plan: workflowExecutionPlan(activeWorkflow),
              previews: {},
              artifacts: {},
              start_time: new Date().toISOString(),
              options: { cloud: true, dashboard_url: cloudResult.dashboard_url },
              cloud_preview_graph: parseCloudPreviewGraph(activeWorkflow),
            });
            pollCloudRun(result.run_id, { workflow_id: activeWorkflow.id, workflow_name: activeWorkflow.name, execution_plan: workflowExecutionPlan(activeWorkflow) });
          }
          continue;
        }
        addRun({
          run_id: result.run_id,
          status: 'pending',
          workflow_name: result.workflow_name || batchName,
          node_statuses: [],
          node_outputs: {},
          execution_plan: workflowExecutionPlan(activeWorkflow),
          previews: {},
          artifacts: {},
          start_time: new Date().toISOString(),
        });
      }
      if (dryRunPreview) {
        toast.info(t('console.actions.dryRunPreviewGenerated'), {
          message: t('console.actions.dryRunPreviewMessage'),
        });
      } else {
        toast.success(count > 1
          ? t('console.actions.runsQueued', { count })
          : t('console.actions.runQueued'));
        setRunsDrawerOpen(true);
      }
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      const unknownSubmission = err instanceof CloudRunSubmissionError && err.outcomeUnknown;
      if (err instanceof CloudRunSubmissionError) reconcileCloudRunSubmission();
      if (runSubmitted) {
        toast.warning(t('console.actions.runQueued'), {
          message: t('console.actions.runSubmittedButFollowUpFailed', { message: msg }),
        });
      } else if (unknownSubmission) {
        toast.warning('Run submission outcome unknown', {
          message: `Check run history before submitting again. ${msg}`,
        });
      } else {
        toast.error(t('console.actions.runFailedTitle'), { message: msg });
      }
      addLog({
        run_id: 'workflow',
        node_id: 'engine',
        // A post-submission failure is the UI's own follow-up call going wrong,
        // not a failed run. Reporting a run-failure for something already queued
        // -- which then completed normally -- sent the user hunting a problem
        // that did not exist. Observed as a transient auth error on run
        // 71c48448, which finished fine.
        level: runSubmitted || unknownSubmission ? 'warn' : 'error',
        message: runSubmitted
          ? t('console.actions.runSubmittedButFollowUpFailed', { message: msg })
          : unknownSubmission ? `Run submission outcome unknown. Check run history before submitting again. ${msg}`
            : t('console.actions.runFailedLog', { message: msg }),
        timestamp: new Date().toISOString(),
      });
      // Auto-open console so the user sees the error
      setConsoleVisible(true);
      setRailTab('console');
    }
    setIsRunning(false);
  }, [activeWorkflow, validate, submitRun, cacheEnabled, addLog, addRun, batchCount, dryRunPreview, resumeCheckpoint?.checkpoint, setConsoleVisible, setRailTab, t, getBool, editorMode, pollCloudRun, computeSpec, stageCloudRunInputs, reconcileCloudRunSubmission]);

  const handleBatchSheetSubmit = useCallback(async (runs: SampleSheetRun[]) => {
    if (runs.length === 0) return;
    setIsRunning(true);
    try {
      await validate(activeWorkflow);
      for (const sampleRun of runs) {
        const result = await submitRun(sampleRun.workflow, {
          no_cache: !cacheEnabled,
          name: sampleRun.name,
          parameters: sampleRun.parameters,
        });
        addRun({
          run_id: result.run_id,
          status: 'pending',
          workflow_name: result.workflow_name || sampleRun.name,
          node_statuses: [],
          node_outputs: {},
          execution_plan: workflowExecutionPlan(sampleRun.workflow),
          previews: {},
          artifacts: {},
          start_time: new Date().toISOString(),
        });
      }
      toast.success(t('console.actions.sampleSheetRunsQueued', { count: runs.length }));
      setRunsDrawerOpen(true);
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      toast.error(t('console.actions.sampleSheetBatchFailed'), { message: msg });
      addLog({
        run_id: 'workflow',
        node_id: 'engine',
        level: 'error',
        message: t('console.actions.sampleSheetBatchFailedLog', { message: msg }),
        timestamp: new Date().toISOString(),
      });
    } finally {
      setIsRunning(false);
    }
  }, [activeWorkflow, addLog, addRun, cacheEnabled, setRailTab, submitRun, t, validate]);

  // Local "Run on Cloud": send the current workflow to BioNodulo Cloud (persist
  // to the team DB + submit to the Batch runner) instead of running it on this
  // machine. Requires a signed-in cloud account; otherwise opens sign-in. Phase 1
  // handles workflows with no local-file inputs (file pre-flight upload lands in
  // Phase 2, sharing the transfer engine).
  const handleRunOnCloud = useCallback(async () => {
    const signedIn = Boolean(authUser) || Boolean(cloudConfig?.user);
    if (!signedIn) {
      if (clerk.clerkEnabled) clerk.openSignIn();
      else toast.info(t('console.actions.cloudSignInRequired', { defaultValue: 'Sign in to BioNodulo Cloud first.' }));
      setRailTab('user');
      return;
    }
    if (!editorMode && !cloudConfig?.accountUrl) {
      toast.error(t('console.actions.cloudNotConfigured', { defaultValue: 'BioNodulo Cloud is not configured.' }));
      return;
    }
    setIsRunning(true);
    try {
      await validate(activeWorkflow);
      const parameterOverrides = await promptWorkflowRunParameters(activeWorkflow.parameters, promptDialog, {
        title: t('parameters.runPromptTitle'),
        message: parameter => (
          parameter.description
            ? `${parameter.name} (${parameter.type}) — ${parameter.description}`
            : `${parameter.name} (${parameter.type})`
        ),
        confirmLabel: t('parameters.runPromptConfirm'),
        cancelLabel: t('parameters.runPromptCancel'),
      });
      if (parameterOverrides === null) return;
      // Use the same canonical input preflight as the shared editor's Run
      // button so local and cloud paths cannot drift again.
      const inputs = await stageCloudRunInputs(activeWorkflow, parameterOverrides);
      const result = await submitRun(activeWorkflow, {
        forceCloud: true,
        name: activeWorkflow.name,
        compute: specToRunBody(computeSpec),
        inputs,
        parameters: parameterOverrides,
      }) as RunRecord & { cloud?: boolean; dashboard_url?: string };
      addLog({
        run_id: result.run_id || 'cloud', node_id: 'engine', level: 'info',
        message: t('console.actions.cloudRunSubmitted', { defaultValue: 'Run submitted to the cloud — streaming progress below.' }),
        detail: result.dashboard_url || '', timestamp: new Date().toISOString(),
      });
      setConsoleVisible(true);
      setRailTab('console');
      if (result.run_id) {
        cloudRunCanvasSources.current.set(result.run_id, cloudRunWorkflowKey(activeWorkflow));
        addRun({
          run_id: result.run_id, status: 'pending',
          workflow_id: activeWorkflow.id,
          workflow_name: result.workflow_name || activeWorkflow.name,
          node_statuses: [], node_outputs: {},
          execution_plan: workflowExecutionPlan(activeWorkflow),
          previews: {}, artifacts: {}, start_time: new Date().toISOString(),
          options: { cloud: true, dashboard_url: result.dashboard_url },
          cloud_preview_graph: parseCloudPreviewGraph(activeWorkflow),
        });
        pollCloudRun(result.run_id, { workflow_id: activeWorkflow.id, workflow_name: activeWorkflow.name, execution_plan: workflowExecutionPlan(activeWorkflow) });
        setRunsDrawerOpen(true);
      }
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      if (err instanceof CloudRunSubmissionError) reconcileCloudRunSubmission();
      if (err instanceof CloudRunSubmissionError && err.outcomeUnknown) {
        toast.warning('Run submission outcome unknown', { message: `Check run history before submitting again. ${msg}` });
      } else {
        toast.error(t('console.actions.cloudRunFailed', { defaultValue: 'Cloud run failed' }), { message: msg });
      }
      const unknownSubmission = err instanceof CloudRunSubmissionError && err.outcomeUnknown;
      addLog({ run_id: 'cloud', node_id: 'engine', level: unknownSubmission ? 'warn' : 'error',
        message: unknownSubmission ? `Run submission outcome unknown. Check run history before submitting again. ${msg}` : msg,
        timestamp: new Date().toISOString() });
      setConsoleVisible(true);
      setRailTab('console');
    } finally {
      setIsRunning(false);
    }
  }, [authUser, cloudConfig, clerk, editorMode, validate, activeWorkflow, promptDialog, submitRun, computeSpec, addLog, addRun, pollCloudRun, setConsoleVisible, setRailTab, setRunsDrawerOpen, setIsRunning, stageCloudRunInputs, t, reconcileCloudRunSubmission]);

  const handleRunSelected = useCallback(async (nodeIds: string[]) => {
    if (nodeIds.length === 0) return;
    setIsRunning(true);
    try {
      const v = await validate(activeWorkflow);
      if (v && v.valid === false && Array.isArray(v.errors) && v.errors.length > 0) {
        const firstError = String(v.errors[0]);
        const knownIds = new Set(activeWorkflow.nodes.map(n => n.id));
        const tokens = firstError.match(/[A-Za-z0-9_-]+/g) || [];
        const targetId = tokens.find(token => knownIds.has(token));
        toast.error(t('console.actions.validationFailed', { count: v.errors.length }), {
          message: firstError,
          actions: targetId
            ? [{ label: t('console.actions.jumpToNode'), onClick: () => canvasRef.current?.focusNode(targetId), dismiss: true }]
            : undefined,
        });
        setIsRunning(false);
        return;
      }
      const parameterOverrides = await promptWorkflowRunParameters(activeWorkflow.parameters, promptDialog, {
        title: t('parameters.runPromptTitle'),
        message: parameter => (
          parameter.description
            ? `${parameter.name} (${parameter.type}) — ${parameter.description}`
            : `${parameter.name} (${parameter.type})`
        ),
        confirmLabel: t('parameters.runPromptConfirm'),
        cancelLabel: t('parameters.runPromptCancel'),
      });
      if (parameterOverrides === null) {
        setIsRunning(false);
        return;
      }
      const result = await submitRun(activeWorkflow, {
        no_cache: !cacheEnabled,
        target_nodes: nodeIds,
        name: `${activeWorkflow.name || t('common.untitled')} (${t('workflowNaming.selectionSuffix')})`,
        parameters: parameterOverrides,
      });
      addRun({
        run_id: result.run_id,
        status: 'pending',
        workflow_name: result.workflow_name || `${activeWorkflow.name || t('common.untitled')} (${t('workflowNaming.selectionSuffix')})`,
        node_statuses: [],
        node_outputs: {},
        execution_plan: workflowExecutionPlan(activeWorkflow, nodeIds),
        previews: {},
        artifacts: {},
        start_time: new Date().toISOString(),
      });
      setRunsDrawerOpen(true);
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      addLog({
        run_id: 'workflow',
        node_id: 'engine',
        level: 'error',
        message: t('console.actions.selectedRunFailedLog', { message: msg }),
        timestamp: new Date().toISOString(),
      });
      setConsoleVisible(true);
      setRailTab('console');
    }
    setIsRunning(false);
  }, [activeWorkflow, addLog, addRun, cacheEnabled, submitRun, validate, setRailTab, t]);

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
    const { saveWorkflowSnippet } = await import('./state/workflowSnippets');
    if (browserStorageScopeRef.current !== browserStorageOwnership) return;
    saveWorkflowSnippet({ name, nodes: snippetNodes, edges: snippetEdges }, browserStorageScope);
    toast.success(t('snippets.savedTitle'), { message: t('snippets.savedMessage', { count: snippetNodes.length }) });
  }, [activeWorkflow, t, browserStorageScope, browserStorageOwnership]);

  const revealInsertedSnippet = useCallback((options: Parameters<WorkflowCanvasRef['fitView']>[0]) => canvasRef.current?.fitView(options), []);
  const handleInsertSnippet = useInsertWorkflowSnippet({
    storageScope: browserStorageScope,
    workflow: activeWorkflow,
    objectInfo,
    isCurrent: isCurrentHistory,
    commitPatch: commitHistoryPatch,
    getViewport: getHistoryViewport,
    onInserted: revealInsertedSnippet,
  });

  // Restore the saved viewport whenever the user switches workflow tabs.
  const prevActiveIndexRef = useRef(activeIndex);
  const workflowsRef = useRef(workflows);
  useEffect(() => { workflowsRef.current = workflows; }, [workflows]);
  useEffect(() => {
    // Runs ONLY on a tab switch (activeIndex change). It must NOT depend on
    // `workflows` — that changes on every node drag/edit, which would re-run this
    // and snap the camera (setViewport/fitView) mid-interaction. Read the latest
    // workflows via ref instead.
    const prev = prevActiveIndexRef.current;
    if (prev === activeIndex) return;
    const wfs = workflowsRef.current;
    // Save the outgoing tab's viewport.
    const prevId = wfs[prev]?.id;
    if (prevId) {
      const vp = canvasRef.current?.getViewport?.();
      if (vp) {
        viewportByWorkflowRef.current[prevId] = vp;
        persistViewportStore();
      }
    }
    prevActiveIndexRef.current = activeIndex;
    // Restore the incoming tab's viewport, if any. Wait two RAFs so the
    // canvas has finished laying out the new workflow's nodes before we set
    // the viewport — otherwise fitView from elsewhere could clobber us.
    const incomingId = wfs[activeIndex]?.id;
    if (incomingId) {
      const saved = viewportByWorkflowRef.current[incomingId];
      const incomingHasNodes = (wfs[activeIndex]?.nodes?.length ?? 0) > 0;
      requestAnimationFrame(() => {
        requestAnimationFrame(() => {
          if (saved) {
            canvasRef.current?.setViewport(saved);
          } else if (incomingHasNodes) {
            // No stored viewport (first open of a workflow this session): fit to
            // the nodes rather than leaving the canvas at the origin, where a
            // workflow saved far from (0,0) would render blank until a manual fit.
            canvasRef.current?.fitView();
          }
        });
      });
    }
  }, [activeIndex, persistViewportStore]);

  const handleCancelRun = useCallback(async (run: RunRecord) => {
    const ok = await confirmDialog(consoleActionCopy.cancelRunDialog(run));
    if (!ok) return;
    try {
      if (run.options?.cloud === true) {
        await cancelCloudRun(run.run_id);
      } else {
        await apiPost(`/api/queue/${encodeURIComponent(run.run_id)}/cancel`);
      }
      updateRun(run.run_id, { status: 'cancelled', end_time: new Date().toISOString() });
      toast.warning(consoleActionCopy.toast.runCancelled, { message: run.workflow_name || run.run_id });
    } catch (err) {
      logError('app.queue.cancel', err);
      toast.error(consoleActionCopy.error.couldNotCancelRun, { message: err instanceof Error ? err.message : String(err) });
    }
  }, [consoleActionCopy, updateRun]);

  const handleLoadRunWorkflow = useCallback(async (run: RunRecord) => {
    try {
      if (run.options?.cloud === true) {
        if (!run.workflow_id) throw new Error(consoleActionCopy.error.noRunWorkflowSnapshot);
        if (!await openCloudWorkflow(run.workflow_id)) throw new Error(consoleActionCopy.error.couldNotLoadWorkflow);
        pollCloudRun(run.run_id, { workflow_id: run.workflow_id, workflow_name: run.workflow_name });
        toast.success(consoleActionCopy.toast.workflowLoadedFromRun, { message: run.workflow_name });
        return;
      }
      const data = await apiGet<{ workflow?: Workflow; workflow_name?: string }>(
        `/api/runs/${encodeURIComponent(run.run_id)}`,
      );
      const workflow = data.workflow;
      if (!workflow || !Array.isArray(workflow.nodes)) {
        throw new Error(consoleActionCopy.error.noRunWorkflowSnapshot);
      }
      const named: Workflow = {
        ...workflow,
        name: workflow.name || run.workflow_name || consoleActionCopy.loadedRunWorkflowName(run),
      };
      addWorkflow(withWorkflowId(named, editorMode ? createWorkflowId() : named.id || createWorkflowId()));
      toast.success(consoleActionCopy.toast.workflowLoadedFromRun, { message: named.name });
      requestAnimationFrame(() => {
        requestAnimationFrame(() => canvasRef.current?.fitView());
      });
    } catch (err) {
      logError('app.run.loadWorkflow', err);
      toast.error(consoleActionCopy.error.couldNotLoadWorkflow, { message: err instanceof Error ? err.message : String(err) });
    }
  }, [addWorkflow, consoleActionCopy, editorMode, openCloudWorkflow, pollCloudRun]);

  const handleRetryRun = useCallback(async (run: RunRecord) => {
    try {
      if (run.options?.cloud === true) {
        if (!run.workflow_id) throw new Error(consoleActionCopy.error.noRunWorkflowSnapshot);
        if (!await openCloudWorkflow(run.workflow_id)) throw new Error(consoleActionCopy.error.couldNotLoadWorkflow);
        pollCloudRun(run.run_id, {
          workflow_id: run.workflow_id, workflow_name: run.workflow_name, start_time: run.start_time,
        });
        toast.info(t('console.actions.currentWorkflowOpened', { defaultValue: 'Current saved workflow opened' }), {
          message: t('console.actions.reviewCurrentWorkflow', {
            defaultValue: 'The graph may have changed since this run. Review its inputs and compute settings before selecting Run.',
          }),
        });
        return;
      }
      const data = await apiPost<{ run_id: string; status?: string }>(
        `/api/runs/${encodeURIComponent(run.run_id)}/retry`,
      );
      addRun({
        run_id: data.run_id,
        status: 'pending',
        workflow_name: consoleActionCopy.retryWorkflowName(run),
        node_statuses: [],
        node_outputs: {},
        execution_plan: run.execution_plan ?? [],
        previews: {},
        artifacts: {},
        start_time: new Date().toISOString(),
      });
      setRunsDrawerOpen(true);
      toast.success(consoleActionCopy.toast.retryQueued, { message: data.run_id });
    } catch (err) {
      logError('app.run.retry', err);
      toast.error(consoleActionCopy.error.couldNotRetryRun, { message: err instanceof Error ? err.message : String(err) });
    }
  }, [addRun, consoleActionCopy, openCloudWorkflow, pollCloudRun, t]);

  const handleMoveRun = useCallback(async (run: RunRecord, direction: 'up' | 'down') => {
    const pending = queuedRuns.filter(candidate => candidate.status === 'pending');
    const currentIndex = pending.findIndex(candidate => candidate.run_id === run.run_id);
    if (currentIndex < 0) return;
    const nextIndex = direction === 'up' ? Math.max(0, currentIndex - 1) : Math.min(pending.length - 1, currentIndex + 1);
    if (nextIndex === currentIndex) return;
    try {
      await apiPost('/queue/reorder', { run_id: run.run_id, index: nextIndex });
      setRuns(prev => {
        const next = [...prev];
        const from = next.findIndex(candidate => candidate.run_id === run.run_id);
        const targetRunId = pending[nextIndex]?.run_id;
        const to = next.findIndex(candidate => candidate.run_id === targetRunId);
        if (from < 0 || to < 0) return prev;
        const [removed] = next.splice(from, 1);
        next.splice(to, 0, removed);
        return next;
      });
    } catch (err) {
      logError('app.queue.reorder', err);
      toast.error(consoleActionCopy.error.couldNotReorderQueue, { message: err instanceof Error ? err.message : String(err) });
    }
  }, [consoleActionCopy, queuedRuns, setRuns]);

  const handleClearQueue = useCallback(async () => {
    const ok = await confirmDialog(consoleActionCopy.clearQueueDialog());
    if (!ok) return;
    try {
      await apiPost('/queue/clear');
      setRuns(prev => prev.filter(run => run.status !== 'pending'));
      toast.success(consoleActionCopy.toast.queueCleared);
    } catch (err) {
      logError('app.queue.clear', err);
      toast.error(consoleActionCopy.error.couldNotClearQueue, { message: err instanceof Error ? err.message : String(err) });
    }
  }, [consoleActionCopy, setRuns]);

  const handleClearHistory = useCallback(async () => {
    const ok = await confirmDialog(consoleActionCopy.clearHistoryDialog());
    if (!ok) return;
    try {
      await apiPost('/history/clear');
      setRuns(prev => prev.filter(run => run.status === 'pending' || run.status === 'running'));
      toast.success(consoleActionCopy.toast.historyCleared);
    } catch (err) {
      logError('app.history.clear', err);
      toast.error(consoleActionCopy.error.couldNotClearHistory, { message: err instanceof Error ? err.message : String(err) });
    }
  }, [consoleActionCopy, setRuns]);

  const handleDeleteHistoryEntry = useCallback(async (run: RunRecord) => {
    try {
      await apiDelete(`/history/${encodeURIComponent(run.run_id)}`);
      setRuns(prev => prev.filter(r => r.run_id !== run.run_id));
    } catch (err) {
      logError('app.history.delete', err);
      const detail = err instanceof ApiError ? `${err.status} ${err.statusText}` : err instanceof Error ? err.message : String(err);
      toast.error(consoleActionCopy.error.couldNotDeleteRun, { message: detail });
    }
  }, [consoleActionCopy, setRuns]);

  const handleSaveTemplate = useCallback(async (draft: TemplateSaveDraft) => {
    const token = getToken();
    if (!collabSessionActive || !token || !activeWorkflowId) {
      await alertDialog(appCollabCopy.saveTemplateUnavailableDialog());
      return;
    }
    try {
      await publishCollabWorkflowSnapshot(activeWorkflow);
      await apiPost('/api/collab/templates', {
        workflow_id: activeWorkflowId,
        title: draft.name,
        description: draft.description,
        category: draft.category,
        tags: draft.tags,
        is_public: false,
      });
      toast.success(appCollabCopy.toast.templateSaved, { message: draft.name });
    } catch (err) {
      logError('app.template.save', err);
      toast.error(appCollabCopy.error.saveTemplateFailed, { message: err instanceof Error ? err.message : String(err) });
    }
  }, [activeWorkflow, activeWorkflowId, appCollabCopy, collabSessionActive, publishCollabWorkflowSnapshot]);

  const handleToggleQueue = useCallback(() => {
    activateConsolePanel(consoleLayout.exclusive, setRunsDrawerOpen, closeConsoleForPanel, true);
  }, [consoleLayout.exclusive, closeConsoleForPanel]);

  const handleLoadTemplate = useCallback(async (template: TemplateInfo) => {
    logTelemetry('template.load', { id: template.id, name: template.name, category: template.category });
    const wf = await fetchTemplateWorkflow(template);
    if (!wf || browserStorageScopeRef.current !== browserStorageOwnership) {
      return;
    }
    if (collabSessionActive || editorMode) {
      // Keep the SAME workflow id and replace its content. Collab needs this so
      // a shared room stays on one id; the cloud editor needs it so the template
      // persists to the DB-backed workflow (a new client-id tab would 404 on
      // autosave and be lost on reload).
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
      }
    } else {
      addWorkflow(withWorkflowId(wf));
    }
    rememberRecentWorkflow({
      id: wf.id || activeWorkflowId,
      name: wf.name || template.name || t('common.untitled'),
      source: 'template',
      filename: template.filename,
      thumbnailUrl: (template as { thumbnail_url?: string }).thumbnail_url || renderRecentThumbnail(wf),
      nodeCount: wf.nodes?.length ?? 0,
    }, browserStorageScope);
    // Auto-fit view after nodes render
    requestAnimationFrame(() => {
      requestAnimationFrame(() => canvasRef.current?.fitView());
    });
    // Resolve is auto-triggered by the activeWorkflow useEffect
  }, [activeIndex, activeWorkflowId, addWorkflow, collabDoc, collabSessionActive, editorMode, publishCollabWorkflowSnapshot, setWorkflow, t, browserStorageScope, browserStorageOwnership]);

  const handleImport = useCallback((wf: Workflow) => {
    if (browserStorageScopeRef.current !== browserStorageOwnership) return;
    logTelemetry('workflow.import', { name: wf.name, nodes: wf.nodes?.length ?? 0 });
    const imported = withWorkflowId(wf, editorMode && !collabSessionActive
      ? createWorkflowId() : wf.id || activeWorkflowId);
    let openedId = imported.id || activeWorkflowId;
    if (collabSessionActive) {
      const sharedWorkflow = withWorkflowId(wf, activeWorkflowId);
      updateWorkflow(activeIndex, sharedWorkflow);
      if (collabDoc) {
        workflowToDoc(sharedWorkflow, collabDoc);
      }
      void publishCollabWorkflowSnapshot(sharedWorkflow);
    } else {
      openedId = addWorkflow(imported) || openedId;
    }
    rememberRecentWorkflow({
      id: openedId,
      name: wf.name || t('workflowImport.importedFallbackName'),
      source: 'import',
      thumbnailUrl: renderRecentThumbnail(wf),
      nodeCount: wf.nodes?.length ?? 0,
    }, browserStorageScope);
    // Auto-fit view after nodes render
    requestAnimationFrame(() => {
      requestAnimationFrame(() => canvasRef.current?.fitView());
    });
    // Resolve is auto-triggered by the activeWorkflow useEffect
  }, [activeIndex, activeWorkflowId, addWorkflow, collabDoc, collabSessionActive, editorMode, publishCollabWorkflowSnapshot, t, updateWorkflow, browserStorageScope, browserStorageOwnership]);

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

  const togglePanel = useCallback((tab: Exclude<RailTab, null>) => {
    if (tab === 'console') {
      handleToggleQueue();
      return;
    }
    setRailTab(prev => consoleHidesRailPanel(consoleLayout.exclusive, consoleOpen, focusMode, Boolean(floatingPanels[tab])) || prev !== tab ? tab : null);
  }, [handleToggleQueue, setRailTab, consoleLayout.exclusive, consoleOpen, focusMode, floatingPanels]);

  const appCommands = useMemo<CommandItem[]>(() => {
    const baseCommands: CommandItem[] = [
      {
        id: 'workflow.run',
        label: t('commandPalette.commands.workflow.run'),
        description: activeWorkflow.name || t('commandPalette.commands.workflow.currentWorkflow'),
        group: 'Workflow',
        groupLabelKey: 'commandPalette.groups.workflow',
        shortcut: getBinding('workflow.run') ?? undefined,
        onSelect: () => void handleRun(),
      },
      {
        id: 'workflow.runSelected',
        label: t('commandPalette.commands.workflow.runSelected'),
        description: t('commandPalette.commands.workflow.runSelectedDescription'),
        group: 'Workflow',
        groupLabelKey: 'commandPalette.groups.workflow',
        onSelect: () => canvasRef.current?.executeSelected(),
      },
      {
        id: 'workflow.groupSelection',
        label: t('canvas.group.create'),
        description: t('canvas.group.createDescription'),
        group: 'Workflow',
        groupLabelKey: 'commandPalette.groups.workflow',
        onSelect: () => canvasRef.current?.createGroupFromSelection(),
      },
      {
        id: 'workflow.saveSnippet',
        label: t('snippets.savePromptTitle'),
        description: t('snippets.saveCommandDescription'),
        group: 'Workflow',
        groupLabelKey: 'commandPalette.groups.workflow',
        onSelect: () => handleSaveSnippet(),
      },
      {
        id: 'workflow.insertSnippet',
        label: t('snippets.insertCommandLabel'),
        description: t('snippets.insertCommandDescription'),
        group: 'Workflow',
        groupLabelKey: 'commandPalette.groups.workflow',
        onSelect: () => handleInsertSnippet(),
      },
      {
        id: 'workflow.doctor',
        label: t('commandPalette.commands.workflow.doctor'),
        description: t('commandPalette.commands.workflow.doctorDescription'),
        group: 'Workflow',
        groupLabelKey: 'commandPalette.groups.workflow',
        onSelect: () => setShowDoctor(true),
      },
      {
        id: 'workflow.copyShareUrl',
        label: t('commandPalette.commands.share.copyUrl'),
        description: t('commandPalette.commands.share.copyUrlDescription'),
        group: 'Workflow',
        groupLabelKey: 'commandPalette.groups.workflow',
        onSelect: async () => {
          const url = buildShareUrl(activeWorkflow);
          if (!url) { toast.error(t('workflowShare.copyUrlBuildError')); return; }
          if (url.length > 32_000) {
            toast.warning(t('workflowShare.copyUrlTooLarge'), { message: t('workflowShare.copyUrlTooLargeMessage') });
          }
          try {
            await navigator.clipboard.writeText(url);
            const shareUrlSize = new Intl.NumberFormat(i18n.language, {
              minimumFractionDigits: 1,
              maximumFractionDigits: 1,
            }).format(url.length / 1024);
            toast.success(t('workflowShare.copyUrlCopied'), {
              message: t('workflowShare.copyUrlSizeKB', { size: shareUrlSize }),
            });
          } catch {
            // Some browsers block clipboard from non-user gestures — surface
            // the URL inline as a fallback.
            await alertDialog({ title: t('workflowShare.copyUrlDialogTitle'), message: url });
          }
        },
      },
      {
        id: 'workflow.autoName',
        label: t('commandPalette.commands.workflow.autoName'),
        description: t('commandPalette.commands.workflow.autoNameDescription'),
        group: 'Workflow',
        groupLabelKey: 'commandPalette.groups.workflow',
        onSelect: () => {
          const suggestion = suggestWorkflowName(activeWorkflow);
          if (!suggestion) {
            toast.info(t('workflowNaming.toast.needsNodes'));
            return;
          }
          handleRenameTab(activeIndex, suggestion);
          toast.success(t('workflowNaming.toast.renamed'), { message: suggestion });
        },
      },
      {
        id: 'edit.bulkParams',
        label: t('commandPalette.commands.edit.bulkParams'),
        description: t('commandPalette.commands.edit.bulkParamsDescription'),
        group: 'Edit',
        groupLabelKey: 'commandPalette.groups.edit',
        onSelect: () => {
          const selected = canvasRef.current?.getSelectedNodeIds() ?? [];
          if (selected.length < 2) {
            toast.info(t('paramBulk.selectAtLeastTwo'));
            return;
          }
          setShowBulkParam(true);
        },
      },
      {
        id: 'workflow.export',
        label: t('commandPalette.commands.workflow.export'),
        group: 'Workflow',
        groupLabelKey: 'commandPalette.groups.workflow',
        shortcut: getBinding('workflow.export') ?? undefined,
        onSelect: () => setShowExport(true),
      },
      {
        id: 'workflow.import',
        label: t('commandPalette.commands.workflow.import'),
        group: 'Workflow',
        groupLabelKey: 'commandPalette.groups.workflow',
        shortcut: getBinding('workflow.import') ?? undefined,
        onSelect: () => setShowImport(true),
      },
      {
        id: 'nodes.search',
        label: t('commandPalette.commands.nodes.search'),
        description: t('commandPalette.commands.nodes.searchDescription'),
        group: 'Panels',
        groupLabelKey: 'commandPalette.groups.panels',
        shortcut: getBinding('nodes.search') ?? undefined,
        onSelect: () => setRailTab('nodes'),
      },
      {
        id: 'rail.workspace',
        label: t('commandPalette.commands.rail.workspace'),
        group: 'Panels',
        groupLabelKey: 'commandPalette.groups.panels',
        shortcut: getBinding('rail.workspace') ?? undefined,
        onSelect: () => togglePanel('data'),
      },
      {
        id: 'rail.nodes',
        label: t('commandPalette.commands.rail.nodes'),
        group: 'Panels',
        groupLabelKey: 'commandPalette.groups.panels',
        shortcut: getBinding('rail.nodes') ?? undefined,
        onSelect: () => togglePanel('nodes'),
      },
      {
        id: 'rail.templates',
        label: t('commandPalette.commands.rail.templates'),
        group: 'Panels',
        groupLabelKey: 'commandPalette.groups.panels',
        shortcut: getBinding('rail.templates') ?? undefined,
        onSelect: () => togglePanel('templates'),
      },
      {
        id: 'rail.environment',
        label: t('commandPalette.commands.rail.environment'),
        group: 'Panels',
        groupLabelKey: 'commandPalette.groups.panels',
        shortcut: getBinding('rail.environment') ?? undefined,
        onSelect: () => togglePanel('environments'),
      },
      {
        id: 'rail.runtimeArtifacts',
        label: t('commandPalette.commands.rail.runtimeArtifacts'),
        group: 'Panels',
        groupLabelKey: 'commandPalette.groups.panels',
        onSelect: () => togglePanel('runtimeArtifacts'),
      },
      {
        id: 'rail.hpc',
        label: t('commandPalette.commands.rail.hpc'),
        group: 'Panels',
        groupLabelKey: 'commandPalette.groups.panels',
        shortcut: getBinding('rail.hpc') ?? undefined,
        onSelect: () => togglePanel('hpc'),
      },
      {
        id: 'rail.help',
        label: t('commandPalette.commands.rail.help'),
        group: 'Panels',
        groupLabelKey: 'commandPalette.groups.panels',
        shortcut: getBinding('rail.help') ?? undefined,
        onSelect: () => openDocs(),
      },
      {
        id: 'rail.console',
        label: t('commandPalette.commands.rail.console'),
        group: 'Panels',
        groupLabelKey: 'commandPalette.groups.panels',
        shortcut: getBinding('rail.console') ?? undefined,
        onSelect: () => togglePanel('console'),
      },
      {
        id: 'console.toggle',
        label: t('commandPalette.commands.console.toggle'),
        group: 'Panels',
        groupLabelKey: 'commandPalette.groups.panels',
        shortcut: getBinding('console.toggle') ?? undefined,
        onSelect: handleToggleQueue,
      },
      {
        id: 'settings.toggle',
        label: t('commandPalette.commands.settings.toggle'),
        group: 'Panels',
        groupLabelKey: 'commandPalette.groups.panels',
        shortcut: getBinding('settings.toggle') ?? undefined,
        onSelect: () => togglePanel('settings'),
      },
      {
        id: 'ai.open',
        label: t('commandPalette.commands.ai.open'),
        group: 'Tools',
        groupLabelKey: 'commandPalette.groups.tools',
        shortcut: getBinding('ai.open') ?? undefined,
        onSelect: handleOpenAI,
      },
      {
        id: 'shortcuts.open',
        label: t('commandPalette.commands.shortcuts.open'),
        group: 'Tools',
        groupLabelKey: 'commandPalette.groups.tools',
        shortcut: getBinding('shortcuts.open') ?? undefined,
        onSelect: () => setShowShortcuts(true),
      },
      // --- View / canvas ----------------------------------------------------
      {
        id: 'view.focusMode',
        label: focusMode
          ? t('commandPalette.commands.view.exitFocusMode')
          : t('commandPalette.commands.view.enterFocusMode'),
        description: t('commandPalette.commands.view.focusModeDescription'),
        group: 'View',
        groupLabelKey: 'commandPalette.groups.view',
        shortcut: getBinding('view.focusMode') ?? undefined,
        onSelect: toggleFocusMode,
      },
      {
        id: 'view.fitAll',
        label: t('commandPalette.commands.view.fitAll'),
        description: t('commandPalette.commands.view.fitAllDescription'),
        group: 'View',
        groupLabelKey: 'commandPalette.groups.view',
        onSelect: () => canvasRef.current?.fitView(),
      },
      {
        id: 'view.fitSelection',
        label: t('commandPalette.commands.view.fitSelection'),
        description: t('commandPalette.commands.view.fitSelectionDescription'),
        group: 'View',
        groupLabelKey: 'commandPalette.groups.view',
        onSelect: () => {
          const ids = canvasRef.current?.getSelectedNodeIds() ?? [];
          if (ids.length === 0) {
            toast.info(t('canvas.selectNodeFirst'));
            return;
          }
          canvasRef.current?.focusNode(ids[0]);
        },
      },
      {
        id: 'view.toggleMinimap',
        label: t('commandPalette.commands.view.toggleMinimap'),
        group: 'View',
        groupLabelKey: 'commandPalette.groups.view',
        onSelect: () => set('bionodulo.showMinimap', !getBool('bionodulo.showMinimap')),
      },
      {
        id: 'view.toggleLinks',
        label: t('commandPalette.commands.view.toggleLinks'),
        group: 'View',
        groupLabelKey: 'commandPalette.groups.view',
        onSelect: () => set('bionodulo.linksHidden', !getBool('bionodulo.linksHidden')),
      },
      {
        id: 'view.toggleSnapGrid',
        label: t('commandPalette.commands.view.toggleSnapGrid'),
        group: 'View',
        groupLabelKey: 'commandPalette.groups.view',
        onSelect: () => set('bionodulo.snapToGrid', !getBool('bionodulo.snapToGrid')),
      },
      {
        id: 'view.toggleLockViewport',
        label: t('commandPalette.commands.view.toggleLockViewport'),
        group: 'View',
        groupLabelKey: 'commandPalette.groups.view',
        onSelect: () => set('bionodulo.viewportLocked', !getBool('bionodulo.viewportLocked')),
      },
      // --- History ----------------------------------------------------------
      {
        id: 'edit.undo',
        label: t('commandPalette.commands.edit.undo'),
        group: 'Edit',
        groupLabelKey: 'commandPalette.groups.edit',
        shortcut: 'Ctrl+Z',
        onSelect: undo,
      },
      {
        id: 'edit.redo',
        label: t('commandPalette.commands.edit.redo'),
        group: 'Edit',
        groupLabelKey: 'commandPalette.groups.edit',
        shortcut: 'Ctrl+Shift+Z',
        onSelect: redo,
      },
      {
        id: 'edit.autoLayout',
        label: t('commandPalette.commands.edit.autoLayout'),
        description: t('commandPalette.commands.edit.autoLayoutDescription'),
        group: 'Edit',
        groupLabelKey: 'commandPalette.groups.edit',
        onSelect: () => canvasRef.current?.autoLayout(),
      },
      // --- Workflow tabs ----------------------------------------------------
      {
        id: 'workflow.new',
        label: t('commandPalette.commands.workflow.newTab'),
        group: 'Workflow',
        groupLabelKey: 'commandPalette.groups.workflow',
        // Must match the "+" button. A local tab in cloud mode has no id, so it
        // cannot be saved or restored — it looks like a tab and loses the work.
        onSelect: editorMode ? () => void newCloudWorkflow() : addTab,
      },
      {
        // "+" makes a blank workflow, so this is the only way to reach the
        // picker for an existing one.
        id: 'workflow.open',
        label: t('topbar.openWorkflow'),
        group: 'Workflow',
        groupLabelKey: 'commandPalette.groups.workflow',
        onSelect: () => setShowOpenWorkflow(true),
      },
      {
        id: 'workflow.closeTab',
        label: t('commandPalette.commands.workflow.closeTab'),
        group: 'Workflow',
        groupLabelKey: 'commandPalette.groups.workflow',
        onSelect: () => closeTab(activeIndex),
      },
      {
        id: 'workflow.duplicateTab',
        label: t('workflowTabs.duplicateCurrent'),
        group: 'Workflow',
        groupLabelKey: 'commandPalette.groups.workflow',
        onSelect: () => handleDuplicateTab(activeIndex),
      },
      {
        id: 'workflow.batchSheet',
        label: t('commandPalette.commands.workflow.batchSheet'),
        description: t('commandPalette.commands.workflow.batchSheetDescription'),
        group: 'Workflow',
        groupLabelKey: 'commandPalette.groups.workflow',
        onSelect: () => setShowBatchSheet(true),
      },
      // --- Cache / runtime --------------------------------------------------
      {
        id: 'cache.toggle',
        label: t('commandPalette.commands.cache.toggle'),
        group: 'Workflow',
        groupLabelKey: 'commandPalette.groups.workflow',
        onSelect: () => set('bionodulo.cacheEnabled', !getBool('bionodulo.cacheEnabled')),
      },
      {
        id: 'cache.clear',
        label: t('commandPalette.commands.cache.clear'),
        group: 'Workflow',
        groupLabelKey: 'commandPalette.groups.workflow',
        onSelect: async () => {
          try {
            const data = await apiPost<{ entries_deleted?: number }>('/api/cache/clear');
            toast.success(t('settings.cache.clearedTitle'), {
              message: t('settings.cache.entriesDeleted', { count: data.entries_deleted || 0 }),
            });
          } catch (err) {
            logError('app.cache.clear', err);
            toast.error(t('settings.cache.clearFailed'), { message: err instanceof Error ? err.message : String(err) });
          }
        },
      },
      {
        id: 'queue.clear',
        label: t('commandPalette.commands.queue.clear'),
        group: 'Workflow',
        groupLabelKey: 'commandPalette.groups.workflow',
        onSelect: () => void handleClearQueue(),
      },
      // --- Logs / console ---------------------------------------------------
      {
        id: 'logs.clear',
        label: t('commandPalette.commands.logs.clear'),
        group: 'Tools',
        groupLabelKey: 'commandPalette.groups.tools',
        onSelect: clearLogs,
      },
      // --- Help / onboarding ------------------------------------------------
      {
        id: 'help.gettingStarted',
        label: t('commandPalette.commands.help.gettingStarted'),
        group: 'Tools',
        groupLabelKey: 'commandPalette.groups.tools',
        onSelect: () => setShowGettingStarted(true),
      },
      {
        id: 'help.shortcuts',
        label: t('commandPalette.commands.help.shortcutsAlias'),
        group: 'Tools',
        groupLabelKey: 'commandPalette.groups.tools',
        onSelect: () => setShowShortcuts(true),
      },
    ];

    const paletteCommands = palettes.map(palette => {
      const name = paletteDisplayName(palette, t);
      return {
        id: `palette.${palette.id}`,
        label: t('commandPalette.commands.palette.use', { name }),
        description: palette.descriptionKey
          ? t(palette.descriptionKey, { defaultValue: palette.description })
          : palette.description,
        group: 'Appearance',
        groupLabelKey: 'commandPalette.groups.appearance',
        onSelect: () => setPalette(palette.id),
      };
    });

    return [...baseCommands, ...paletteCommands];
  }, [
    activeIndex,
    activeWorkflow.name,
    addTab,
    clearLogs,
    closeTab,
    editorMode,
    focusMode,
    get,
    getBinding,
    getBool,
    handleInsertSnippet,
    handleOpenAI,
    handleClearQueue,
    handleDuplicateTab,
    handleRun,
    handleToggleQueue,
    i18n.language,
    t,
    newCloudWorkflow,
    palettes,
    redo,
    set,
    setPalette,
    setRailTab,
    setShowOpenWorkflow,
    toggleFocusMode,
    togglePanel,
    undo,
  ]);

  useRegisteredCommands('app', appCommands);

  // Unified search: surface "Add {Node}" entries for every registered node
  // type plus recent-workflow entries so Ctrl+P doubles as a way to
  // create nodes and reopen workflows without leaving the keyboard.
  const dynamicCommands = useMemo<CommandItem[]>(() => {
    const items: CommandItem[] = [];
    const metas = Object.values(objectInfo);
    for (const meta of metas) {
      items.push({
        id: `addNode.${meta.id}`,
        label: t('nodePalette.addNodeTitle', { name: meta.display_name }),
        description: meta.description || nodeCategoryDisplayLabel(meta.category, t, t('nodePalette.otherCategory')),
        group: 'Add Node',
        groupLabelKey: 'nodePalette.addNode',
        keywords: [meta.id, meta.category, ...(meta.search_aliases || []), ...(meta.requires_external_tools || [])],
        onSelect: () => {
          if (!isCurrentHistory()) return;
          const vp = canvasRef.current?.getViewport();
          const world = vp
            ? { x: (-vp.x + window.innerWidth / 2) / vp.scale, y: (-vp.y + window.innerHeight / 2) / vp.scale }
            : { x: 100, y: 100 };
          const newNode: WorkflowNode = {
            id: `${meta.id}_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`,
            type: meta.id,
            position: [Math.round(world.x), Math.round(world.y)],
            params: defaultsFor(meta),
            node_info: meta,
            ui: { title: meta.display_name },
          };
          commitHistoryPatch({ nodes: [...activeWorkflowRef.current.nodes, newNode] });
        },
      });
    }
    // Recent workflows: dynamic require to avoid pulling the module on first
    // paint if nothing is open yet.
    try {
      const recents = getRecentWorkflows(browserStorageScope);
      for (const entry of recents.slice(0, 12)) {
        items.push({
          id: `recent.${entry.id}`,
          label: t('commandPalette.openRecentWorkflow', { name: entry.name }),
          description: entry.filename || t('commandPalette.recentWorkflowFallback'),
          group: 'Workflow',
          groupLabelKey: 'commandPalette.groups.workflow',
          onSelect: async () => {
            if (browserStorageScopeRef.current !== browserStorageOwnership) return;
            if (entry.filename) {
              const template = { id: entry.id, name: entry.name, filename: entry.filename, category: '', tags: [], tools: [], description: '', node_count: 0 } as TemplateInfo;
              await handleLoadTemplate(template);
            }
          },
        });
      }
    } catch { /* ignore */ }
    return items;
  }, [objectInfo, commitHistoryPatch, isCurrentHistory, handleLoadTemplate, t, browserStorageScope, browserStorageOwnership]);
  useRegisteredCommands('dynamic', dynamicCommands);

  useGlobalShortcut('commandPalette.open', () => toggleCommandPalette());
  useGlobalShortcut('shortcuts.open', () => setShowShortcuts(true));
  useGlobalShortcut('view.focusMode', toggleFocusMode);
  useGlobalShortcut('nodes.search', () => setRailTab('nodes'));
  useGlobalShortcut('workflow.run', () => { void handleRun(); });
  useGlobalShortcut('workflow.export', () => setShowExport(true));
  useGlobalShortcut('workflow.import', () => setShowImport(true));
  useGlobalShortcut('canvas.undo', undo);
  useGlobalShortcut('canvas.redo', redo);
  useGlobalShortcut('canvas.redoAlternate', redo);
  useGlobalShortcut('settings.toggle', () => togglePanel('settings'));
  useGlobalShortcut('console.toggle', handleToggleQueue);
  useGlobalShortcut('ai.open', handleOpenAI);
  useGlobalShortcut('rail.workspace', () => togglePanel('data'));
  useGlobalShortcut('rail.nodes', () => togglePanel('nodes'));
  useGlobalShortcut('rail.templates', () => togglePanel('templates'));
  useGlobalShortcut('rail.environment', () => togglePanel('environments'));
  useGlobalShortcut('rail.hpc', () => togglePanel('hpc'));
  useGlobalShortcut('rail.help', () => openDocs());
  useGlobalShortcut('rail.console', () => togglePanel('console'));

  const latestWorkflowRef = useRef(activeWorkflow);
  useEffect(() => {
    latestWorkflowRef.current = activeWorkflow;
  }, [activeWorkflow]);

  // Auto-save timer — extracted to useAutoSave.
  useAutoSave({
    autoSaveSetting,
    collabEnabled: collabSessionActive,
    latestWorkflow: activeWorkflow,
    publishCollabWorkflowSnapshot,
    setDirty,
    clearDirtyOnInterval: !editorMode,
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

  const { queueMode, setQueueMode } = useQueueMode({
    enabled: !editorMode,
    dirty: activeDirty,
    isRunning,
    activeNodes: activeWorkflow.nodes,
    runs,
    triggerRun: handleRun,
  });

  useEffect(() => {
    const handler = (event: BeforeUnloadEvent) => {
      // Snapshot the current tab's viewport so refreshing doesn't reset it.
      const currentId = workflows[activeIndex]?.id;
      if (currentId) {
        const vp = canvasRef.current?.getViewport?.();
        if (vp) {
          viewportByWorkflowRef.current[currentId] = vp;
          persistViewportStore();
        }
      }
      if (!hasUnsavedWorkflows) return;
      event.preventDefault();
      event.returnValue = '';
    };
    window.addEventListener('beforeunload', handler);
    return () => window.removeEventListener('beforeunload', handler);
  }, [activeIndex, hasUnsavedWorkflows, persistViewportStore, workflows]);

  // Reset banners when workflow changes
  useEffect(() => {
    setDismissedReport(null);
    clearResolveReport();
  }, [activeIndex, clearResolveReport]);

  const workflowNamesKey = useMemo(() => workflowNameSignature(workflows), [workflows]);
  const tabNames = useMemo(() => workflows.map(w => w.name || t('common.untitled')), [workflowNamesKey, t]);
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
  const latestCanvasRun = runs.find((run, index) => run.options?.cloud === true
    ? canProjectCloudRunOntoWorkflow(run, activeWorkflow, cloudRunCanvasSources.current.get(run.run_id))
    : !editorMode && index === 0);
  const latestNodeStatuses = latestCanvasRun?.node_statuses ?? [];
  const latestNodeStatusKey = useMemo(() => nodeStatusSignature(latestNodeStatuses), [latestNodeStatuses]);
  const nodeStatusMap = useMemo<Map<string, NodeStatus['status']>>(() => (
    new Map(latestNodeStatuses.map(ns => [ns.node_id, ns.status]))
  ), [latestNodeStatusKey]);
  // Node error messages from the latest run. Cleared per-node when the user
  // edits that node so a stale "missing arg" message doesn't linger after a
  // fix. The clear happens in handleNodesChange below.
  const [dismissedErrorNodeIds, setDismissedErrorNodeIds] = useState<Set<string>>(new Set());
  const nodeErrorsMap = useMemo<Map<string, string>>(() => {
    const map = new Map<string, string>();
    for (const ns of latestNodeStatuses) {
      if (ns.status === 'error' && ns.error && !dismissedErrorNodeIds.has(ns.node_id)) {
        map.set(ns.node_id, ns.error);
      }
    }
    return map;
  }, [latestNodeStatusKey, dismissedErrorNodeIds]);
  // Clear dismissed errors when a new run starts so a fresh failure on the
  // same node surfaces again.
  const latestRunId = latestCanvasRun?.run_id;
  useEffect(() => {
    setDismissedErrorNodeIds(new Set());
  }, [latestRunId]);
  // A node renders an inline preview when it registered one under its own id
  // (image_preview, html_preview, table_preview, text_preview, and any
  // analysis node that self-registers a summary), branching by file extension.
  // For the wired image_preview/html_preview nodes we also fall back to the
  // upstream producer's auto-registered output for backward compatibility.
  const liveWorkflowNamesKey = useMemo(() => recordSignature(workflowNames), [workflowNames]);
  const knownWorkflowNames = useMemo(() => ({
    ...Object.fromEntries(workflows.filter(workflow => workflow.id).map(workflow => [workflow.id!, workflow.name || t('common.untitled')])),
    ...workflowNames,
  }), [liveWorkflowNamesKey, t, workflowNamesKey]);
  const appShellClassName = useMemo(() => ([
    'app-shell',
    showAI ? 'ai-open' : '',
    showComments ? 'comments-open' : '',
    runsDrawerOpen ? 'runs-drawer-open' : '',
    (consoleVisible || railTab === 'console') ? 'console-open' : '',
    focusMode ? 'focus-mode' : '',
  ].filter(Boolean).join(' ')), [consoleVisible, focusMode, railTab, runsDrawerOpen, showAI, showComments]);
  // NOTE: The "Unsaved changes / Autosave" pill that used to live in the top
  // bar was removed in Wave L. The amber dot on each workflow tab now carries
  // the dirty signal, and pre-flight save state is still surfaced inline when
  // it matters (e.g. close-tab confirm dialog), so a global pill became noise.

  const closePanel = useCallback((tab: OpenPanelTab) => {
    setOpenPanelTabs(current => current.filter(item => item !== tab));
    setRailTabState(prev => (prev === tab ? null : prev));
  }, []);

  const getPanelLabel = useCallback((tab: OpenPanelTab) => {
    const key = PANEL_LABEL_KEYS[tab];
    if (key) return t(key);
    return registeredPanels.find(panel => panel.id === tab)?.title || String(tab);
  }, [registeredPanels, t]);

  const renderPanelContent = (tab: OpenPanelTab) => {
    const wrap = (name: string, node: ReactNode): ReactNode => (
      <ErrorBoundary name={name} variant="inline" resetKeys={[tab]}>{node}</ErrorBoundary>
    );
    if (tab === 'settings') {
      return wrap('settings', (
        <SettingsPanel
          onClose={() => closePanel(tab)}
          collabEnabled={collabEnabled}
          collabConnected={collabConnected}
          collabConnecting={collabConnecting}
          collabShareLink={collabShareLink}
          hasJoinLink={hasPendingJoinLink}
          onCreateCollabSession={handleCreateCollabSession}
          onJoinCollabSession={() => void handleJoinCollabSession(activeCollabJoinTarget)}
          onLeaveCollabSession={handleLeaveCollabSession}
        />
      ));
    }
    if (tab === 'templates') {
      return wrap('templates', (
        <TemplatesPanel
          onClose={() => closePanel(tab)}
          onLoadTemplate={handleLoadTemplate}
          onSaveTemplate={handleSaveTemplate}
          showSaveTemplateAction
          saveTemplateInitialName={resolveWorkflowName(activeWorkflow)}
          saveTemplateInitialDescription={activeWorkflow.description || ''}
        />
      ));
    }
    if (tab === 'environments') return wrap('environments', <EnvironmentPanel onClose={() => closePanel(tab)} currentWorkflow={activeWorkflow} />);
    if (tab === 'runtimeArtifacts') return wrap('runtimeArtifacts', (
      <RuntimeArtifactsPanel
        onClose={() => closePanel(tab)}
        onResumeCheckpointSelect={setResumeCheckpoint}
      />
    ));
    if (tab === 'hpc') {
      return wrap('hpc', (
        <HPCPanel
          config={hpcConfig}
          onChange={(cfg) => {
            set('bionodulo.hpc.enabled', cfg.enabled);
            set('bionodulo.hpc.backend', cfg.backend);
            set('bionodulo.hpc.partition', cfg.partition || '');
            set('bionodulo.hpc.account', cfg.account || '');
            set('bionodulo.hpc.modules', cfg.modules || []);
            set('bionodulo.hpc.container', cfg.container || '');
            set('bionodulo.hpc.walltime', cfg.walltime || '01:00:00');
            set('bionodulo.hpc.cpus_per_task', cfg.cpus_per_task || 4);
            set('bionodulo.hpc.mem_per_cpu', cfg.mem_per_cpu || '4G');
          }}
          onClose={() => closePanel(tab)}
        />
      ));
    }
    if (tab === 'nodes') {
      return wrap('nodes', (
        <NodeLibraryPanel
          objectInfo={objectInfo}
          loading={objectInfoLoading}
          error={objectInfoError ? t('objectInfo.loadErrorMessage') : null}
          onRetry={() => { void refreshObjectInfo(); }}
          onAddNode={(meta) => {
            const newNode: WorkflowNode = {
              id: `${meta.id}_${Date.now()}`,
              type: meta.id,
              // Where the user is looking, not the flow origin.
              position: newNodePosition(),
              params: defaultsFor(meta),
              node_info: meta,
              ui: { title: meta.display_name },
            };
            handleNodesChange([...activeWorkflow.nodes, newNode]);
            pushHistory();
            if (closeLibraryAfterAdd) closePanel(tab);
          }}
          onAddGeneratedNode={async (nodeId) => {
            const meta = await registerNode(nodeId);
            const newNode: WorkflowNode = {
              id: `${meta.id}_${Date.now()}`,
              type: meta.id,
              position: newNodePosition(),
              params: defaultsFor(meta),
              node_info: meta,
              ui: { title: meta.display_name },
            };
            handleNodesChange([...activeWorkflowRef.current.nodes, newNode]);
            pushHistory();
            if (closeLibraryAfterAdd) closePanel(tab);
          }}
          onAddBlueprint={(bp) => {
            const newNode = instantiateBlueprint(bp, newNodePosition());
            handleNodesChange([...activeWorkflow.nodes, newNode]);
            pushHistory();
            if (closeLibraryAfterAdd) closePanel(tab);
          }}
          onClose={() => closePanel(tab)}
        />
      ));
    }
    if (tab === 'data') {
      return wrap('data', (
        <WorkspacePanel
          onClose={() => closePanel(tab)}
          onOpenSettings={() => setRailTab('settings')}
          onImportWorkflow={handleImport}
        />
      ));
    }
    if (tab === 'user') {
      return wrap('user', <UserPanel onClose={() => closePanel(tab)} clerkAuth={clerk} />);
    }
    if (tab === 'compute') {
      return wrap('compute', (
        <ComputePanel
          onClose={() => closePanel(tab)}
          nodes={activeWorkflow.nodes}
          edges={activeWorkflow.edges}
          objectInfo={objectInfo}
        />
      ));
    }
    const registered = registeredPanels.find(panel => panel.id === tab);
    if (registered) {
      return wrap(`plugin.${tab}`, registered.render());
    }
    return null;
  };

  return (
    <div
      className={`${appShellClassName}${canvasChromeWidth < 300 ? ' canvas-crowded' : ''}${consoleOpen && !focusMode && !consoleChromeFits(editorLayout.height, measuredConsoleHeight, measuredConsoleChromeHeight) ? ' console-chrome-hidden' : ''}`}
      style={{
        '--right-panel-inset': `${consoleLayout.rightInset}px`,
        '--editor-content-top': `${editorLayout.top}px`,
        '--ai-panel-width': `${editorLayout.aiWidth}px`,
        '--left-panel-inset': `${consoleLayout.leftInset}px`,
        '--console-height': `${measuredConsoleHeight}px`,
        '--canvas-chrome-center': `${consoleLayout.leftInset + canvasChromeWidth / 2}px`,
        '--canvas-chrome-width': `${canvasChromeWidth}px`,
      } as Record<string, string>}
    >
      <ConfirmDialogHost />
      <CommandPaletteHost />
      <TransferWindow />
      <KeyboardShortcutsModal open={showShortcuts} onOpenChange={setShowShortcuts} />
      {doiUploadRequest && <DoiUploadOverlay request={doiUploadRequest} />}

      {draggingPanelTab && (
        <>
          <div className={`panel-dropzone panel-dropzone-left ${panelDropZone === 'left' ? 'is-active' : ''}`}>
            <Icon name="dockPanel" size={18} />
            <span>{t('panels.dockLeftDropzone')}</span>
          </div>
          <div className={`panel-dropzone panel-dropzone-right ${panelDropZone === 'right' ? 'is-active' : ''}`}>
            <Icon name="dockPanel" size={18} />
            <span>{t('panels.dockRightDropzone')}</span>
          </div>
        </>
      )}

      <TopBar
        onOpenAI={handleOpenAI}
        runDisabled={collabViewerReadOnly}
        validationValid={validation.valid}
        validationErrors={validation.errors}
        onRun={handleRun}
        hpcStatus={hpcStatus}
        hpcEnabled={hpcEnabled}
        queueMode={queueMode}
        onQueueModeChange={setQueueMode}
        queueCount={queueCount}
        onToggleQueue={handleToggleQueue}
        onRunOnCloud={editorMode ? undefined : handleRunOnCloud}
        dryRunPreview={dryRunPreview}
        onDryRunPreviewChange={setDryRunPreview}
        editorMode={editorMode}
        onHostFullscreen={mcp?.host.canFullscreen?.() ? () => { void mcp.host.fullscreen?.().catch(error => toast.error('Could not open full screen', { message: String(error) })); } : undefined}
        resumeCheckpointLabel={resumeCheckpoint?.label ?? null}
        onOpenRuntimeArtifacts={() => setRailTab('runtimeArtifacts')}
        onResumeCheckpointClear={() => setResumeCheckpoint(null)}
        cloudAccount={cloudMode && cloudConfig ? {
          userName: cloudConfig.user?.name ?? '',
          userEmail: cloudConfig.user?.email ?? '',
          plan: cloudConfig.plan,
          creditsRemaining: cloudConfig.credits?.remaining ?? null,
          accountUrl: cloudConfig.accountUrl,
        } : null}
        collabControls={(
          <CollabBadge
            onToggleComments={handleToggleComments}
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
            isShared={collabIsShared}
            onFollow={followPresenceUser}
            onOpenSettings={() => setRailTab('settings')}
            onCreateSession={handleCreateCollabSession}
            onJoinSession={() => void handleJoinCollabSession(activeCollabJoinTarget)}
            onLeaveSession={handleLeaveCollabSession}
            hasJoinLink={hasPendingJoinLink}
            shareLink={cloudShareLink || collabShareLink}
            reconnectAttempt={collabReconnectAttempt}
            error={collabError}
            offline={collabOffline}
            editorMode={editorMode}
            credits={cloudCredits}
            canInvite={Boolean(authUser) && (editorMode || Boolean(cloudConfig?.accountUrl))}
          />
        )}
      />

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
      {editorMode && (
        <Suspense fallback={null}>
          <OpenWorkflowModal onOpen={(id) => void openCloudWorkflow(id)} onNew={() => void newCloudWorkflow()} />
        </Suspense>
      )}

      <WorkflowTabs
        tabs={tabNames}
        active={activeIndex}
        onChange={setActiveIndex}
        onClose={async (index) => {
          if (editorMode ? cloudUnsavedIds.has(workflows[index]?.id || '') : index === activeIndex && dirty) {
            const wfName = workflows[index]?.name || t('workflowTabs.thisWorkflow');
            const ok = await confirmDialog({
              title: t('workflowTabs.closeUnsavedTitle'),
              message: t('workflowTabs.closeUnsavedMessage', { name: wfName }),
              confirmLabel: t('common.close'),
              tone: 'danger',
            });
            if (!ok) return;
          }
          closeTab(index);
        }}
        onAdd={editorMode ? () => void newCloudWorkflow() : addTab}
        onRename={handleRenameTab}
        onDuplicate={handleDuplicateTab}
        onReorder={handleReorderTabs}
        dirtyIndices={editorMode
          ? new Set(workflows.flatMap((wf, index) => cloudUnsavedIds.has(wf.id || '') ? [index] : []))
          : dirty ? new Set([activeIndex]) : undefined}
      />

      <LeftRail active={railTab} onChange={setRailTab} panelsSuspended={consoleHidesRailPanel(consoleLayout.exclusive, consoleOpen, focusMode, Boolean(railTab && floatingPanels[railTab]))} />

      <ConsolePanelSlot suspended={consoleLayout.exclusive}>
      <RunsDrawer
        open={runsDrawerOpen}
        queue={queuedRuns}
        history={runs}
        onClose={() => setRunsDrawerOpen(false)}
        onCancelRun={handleCancelRun}
        onRetryRun={handleRetryRun}
        onLoadRunWorkflow={handleLoadRunWorkflow}
        onDeleteHistoryEntry={editorMode ? undefined : handleDeleteHistoryEntry}
        onMoveRun={editorMode ? undefined : handleMoveRun}
        onClearQueue={editorMode ? undefined : handleClearQueue}
        onClearHistory={editorMode ? undefined : handleClearHistory}
        allowCompare={!editorMode}
      />
      </ConsolePanelSlot>

      <div
        className="main-canvas"
        onDragOver={(e) => {
          const types = e.dataTransfer.types;
          if (
            types.includes('application/bionodulo-workflow-path')
            || types.includes('application/bionodulo-workspace-file')
          ) {
            e.preventDefault();
            e.dataTransfer.dropEffect = 'copy';
          }
        }}
        onDrop={async (e) => {
          // Workflow JSON drop: import the workflow into the active tab.
          const workflowPath = e.dataTransfer.getData('application/bionodulo-workflow-path');
          if (workflowPath) {
            e.preventDefault();
            try {
              const text = await apiGetText(`/api/workspace/file?path=${encodeURIComponent(workflowPath)}`);
              const wf = JSON.parse(text);
              if (wf && (wf.nodes || Array.isArray(wf))) {
                handleImport(wf);
              }
            } catch { /* ignore */ }
            return;
          }
          // Workspace file drop: spawn an input_file node wired to the path so
          // the user can drop e.g. a FASTQ and have it ready to feed into the
          // first downstream node. Lands at the drop location in world coords.
          const filePath = e.dataTransfer.getData('application/bionodulo-workspace-file');
          if (filePath) {
            e.preventDefault();
            const inputMeta = objectInfo['input_file'];
            if (!inputMeta) {
              toast.warning(appFileActionCopy.error.missingInputFileForDrop);
              return;
            }
            // Native React Flow screen->flow projection places the node exactly
            // under the drop point at any pan/zoom (no manual viewport math).
            const world = canvasRef.current?.screenToFlowPosition(e.clientX, e.clientY)
              ?? { x: e.clientX, y: e.clientY };
            const fileName = filePath.split(/[\\/]/).pop() || appFileActionCopy.fileTypeFallback;
            const newNode: WorkflowNode = {
              id: `input_file_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`,
              type: 'input_file',
              position: [Math.round(world.x), Math.round(world.y)],
              params: { ...defaultsFor(inputMeta), file: filePath },
              node_info: inputMeta,
              ui: { title: fileName },
            };
            if (!commitHistoryPatch({ nodes: [...activeWorkflowRef.current.nodes, newNode] })) return;
            toast.success(appFileActionCopy.toast.fileDropped, { message: fileName });
          }
        }}
      >
        {!cloudMode && !editorMode && hostStatus && !hostStatus.ready && hostStatus !== dismissedHostStatus && (
          <HostPrerequisitesBanner
            status={hostStatus}
            onDismiss={() => setDismissedHostStatus(hostStatus)}
            onOpenConsole={() => { setConsoleVisible(true); setRailTab('console'); }}
            onRecheck={async () => {
              try {
                const raw = await apiGet<unknown>('/api/host_status?refresh=true');
                const result = safeValidateHostStatus(raw);
                if (result.ok) setHostStatus(result.value as HostStatus);
                else logError('host_status.recheck.validate', result.error);
              } catch { /* offline */ }
            }}
          />
        )}
        {(!editorMode || getBool('bionodulo.dependencies.promptBeforeInstall')) && resolveReport && resolveReport.has_issues && resolveReport !== dismissedReport && (
          <MissingDependenciesBanner
            report={resolveReport}
            workflow={activeWorkflow}
            onDismiss={() => setDismissedReport(resolveReport)}
            onOpenConsole={() => { setConsoleVisible(true); setRailTab('console'); }}
            onResolve={() => { resolve(activeWorkflow); }}
          />
        )}
        <WorkflowCanvas
          ref={canvasRef}
          nodes={activeWorkflow.nodes}
          edges={activeWorkflow.edges}
          objectInfo={objectInfo}
          workflowParameters={activeWorkflow.parameters ?? []}
          workflowId={activeWorkflowId}
          workflowName={activeWorkflow.name}
          onNodesChange={handleNodesChange}
          onEdgesChange={handleEdgesChange}
          onPushHistory={pushHistory}
          onUndo={undo}
          onRedo={redo}
          snapToGrid={getBool('bionodulo.snapToGrid')}
          showMinimap={getBool('bionodulo.showMinimap')}
          nodeStatusMap={nodeStatusMap}
          nodeErrorsMap={nodeErrorsMap}
          missingDependencyNodeIds={missingDependencyNodeIds}
          onExecuteSelected={handleRunSelected}
          onOpenNodeLibrary={() => setRailTab('nodes')}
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
        />

        {/* Restored after the native React Flow canvas rewrite dropped it. That
            rewrite replaced its custom Minimap, SelectionToolbox and
            GroupContextMenu with React Flow's MiniMap, NodeToolbar and a group
            node -- but React Flow has no stats widget, so this one was deleted
            with nothing put in its place. Its unit test went in the same
            commit, and the e2e suite did not run in CI, so nothing reported
            the loss. */}
        <DynamicIsland
          portalTarget={consoleOpen ? consoleStatusTarget : null}
          workflow={activeWorkflow}
          hidden={focusMode}
          systemStats={hostFeaturesEnabled}
          doi={doiTelemetry}
        />

        {/* Registered rail panels: docked panels stack from the left edge by
            default, but each panel can be flipped to the right edge so two
            related panels (e.g. node library + node info) can sit side by
            side without the user having to float either of them. */}
        {(() => {
          const floatingTabs = openPanelTabs.filter(tab => !isCenterMenuTab(tab) && floatingPanels[tab]);
          const renderPanel = (tab: OpenPanelTab, side: 'left' | 'right' | 'float', offset: number, fittedWidth?: number) => {
            const index = openPanelTabs.indexOf(tab);
            const width = fittedWidth ?? Math.min(panelWidths[tab] ?? 340, Math.max(0, editorLayout.width - reservedDrawerWidth));
            const floating = floatingPanels[tab];
            const isRight = side === 'right';
            const panelLabel = getPanelLabel(tab);
            const style = floating
              ? { left: Math.max(0, Math.min(floating.x, editorLayout.width - reservedDrawerWidth - width)), top: Math.max(0, Math.min(floating.y, editorLayout.height - 180)), width }
              : isRight
                ? { right: offset, width }
                : { left: offset, width };
            return (
              <ConsolePanelSlot key={tab} suspended={consoleHidesRailPanel(consoleLayout.exclusive, consoleOpen, focusMode, side === 'float')}>
              <div
                className={`rail-panel-wrap ${floating ? 'floating' : ''} ${isRight ? 'docked-right' : ''} ${draggingPanelTab === tab ? 'is-dragging' : ''}`}
                style={style}
              >
                {floating && (
                  <div
                    className="rail-panel-drag-handle"
                    onMouseDown={event => startPanelDrag(tab, event.clientX, event.clientY, floating)}
                    role="presentation"
                  />
                )}
                {/* Toolbar + content share a single Suspense boundary so the
                    float / dock buttons no longer flash onscreen before the
                    lazy panel chunk has resolved. The fallback covers the
                    full panel area until the real UI is ready. */}
                <Suspense fallback={<div className="panel-suspense-fallback"><Spinner size="lg" label={t('panels.loadingPanel', { name: panelLabel })} /></div>}>
                  <div className="rail-panel-toolbar">
                    {!floating && (
                      <button
                        className="rail-panel-dock-side"
                        onClick={() => toggleRightDocked(tab)}
                        title={isRight ? t('panels.dockToLeftSide') : t('panels.dockToRightSide')}
                        aria-label={isRight ? t('panels.moveToLeftSide') : t('panels.moveToRightSide')}
                        type="button"
                      >
                        <Icon name={isRight ? 'chevronLeft' : 'chevronRight'} size={13} />
                      </button>
                    )}
                    <button
                      className="rail-panel-float"
                      onClick={() => toggleFloatingPanel(tab, index)}
                      title={floating ? t('panels.dockPanel') : t('panels.floatPanel')}
                      type="button"
                    >
                      <Icon name={floating ? 'dockPanel' : 'floatPanel'} size={13} />
                    </button>
                  </div>
                  {renderPanelContent(tab)}
                </Suspense>
                <div
                  className={`rail-panel-resizer ${isRight ? 'on-left' : ''}`}
                  role="separator"
                  aria-label={t('panels.resizePanel', { name: panelLabel })}
                  aria-orientation="vertical"
                  aria-valuenow={width}
                  aria-valuemin={280}
                  aria-valuemax={560}
                  tabIndex={0}
                  onMouseDown={event => startPanelResize(tab, event.clientX, width, isRight)}
                  onTouchStart={event => {
                    const t = event.touches[0];
                    if (t) startPanelResize(tab, t.clientX, width, isRight);
                  }}
                  onKeyDown={event => handlePanelResizeKey(tab, isRight, event)}
                />
              </div>
              </ConsolePanelSlot>
            );
          };
          const dockedRendered = fittedDockedPanels.map(panel => renderPanel(panel.id, panel.side, panel.offset, panel.width));
          const floatingRendered = editorLayout.width - reservedDrawerWidth >= Math.min(280, editorLayout.width)
            ? floatingTabs.map(tab => renderPanel(tab, 'float', 0)) : [];
          return [...dockedRendered, ...floatingRendered];
        })()}

        {openPanelTabs.filter(isCenterMenuTab).map(tab => (
          <Suspense key={`center-menu-${tab}`} fallback={<div className="modal-overlay"><Spinner size="lg" label={t('panels.loadingPanel', { name: getPanelLabel(tab) })} /></div>}>
            {renderPanelContent(tab)}
          </Suspense>
        ))}

        {focusMode && (
          <button
            type="button"
            className="focus-mode-exit"
            onClick={toggleFocusMode}
            title={t('commandPalette.commands.view.exitFocusMode')}
          >
            {t('commandPalette.commands.view.exitFocusMode')} <kbd>{getBinding('view.focusMode') ?? 'Ctrl+.'}</kbd>
          </button>
        )}
        {(consoleVisible || railTab === 'console') && (
          <ErrorBoundary name="console" variant="inline" resetKeys={[railTab, consoleVisible]}>
            <BottomConsole
              queue={queuedRuns}
              history={runs}
              onClose={() => { setConsoleVisible(false); if (railTab === 'console') setRailTab(null); }}
              onClearLogs={clearLogs}
              nodeIdToName={nodeIdToNameMap}
              editorMode={editorMode}
              onHeightChange={setMeasuredConsoleHeight}
              statusSlotRef={setConsoleStatusTarget}
              onChromeHeightChange={setMeasuredConsoleChromeHeight}
            />
          </ErrorBoundary>
        )}
      </div>

      <Modals ctx={{
        consoleExclusive: consoleLayout.exclusive,
        activeWorkflow,
        activeWorkflowId,
        activeIndex,
        updateWorkflow,
        activeWorkflowRef,
        bridgeRef,
        canvasRef,
        runs,
        objectInfo,
        currentUser,
        collabEnabled,
        collabInviteToken: activeInviteToken,
        collabShareLink,
        onCreateCollabSession: handleCreateCollabSession,
        getBool,
        set,
        handleImport,
        handleApplyWorkflow,
        handleBatchSheetSubmit,
        handleLoadTemplate,
        publishCollabWorkflowSnapshot,
        comments: workflowComments,
        onAddComment: handleAddComment,
        onResolveComment: handleResolveComment,
        onDeleteComment: handleDeleteComment,
      }} />

    </div>
  );
}
