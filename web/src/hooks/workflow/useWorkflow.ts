import { useState, useCallback, useEffect, useLayoutEffect, useRef, type SetStateAction } from 'react';
import { useAtomValue } from 'jotai';
import type { Workflow, RunRecord, ResolveReport } from '../../types';
import { apiPost, apiRequest } from '../../api/client';
import {
  listCloudWorkflows,
  getCloudWorkflow,
  createCloudWorkflow,
  createCloudWorkflowRow,
  getCurrentUser,
  saveCloudWorkflow,
  workflowDefinition,
  submitCloudRun,
  type CloudRunInputs,
  type CloudWriteContext,
  rowToWorkflow,
  type WorkflowRow,
  WebsiteApiError,
} from '../../api/website';
import { cloudConfigAtom } from '../../state/appAtoms';
import { addRun, setRuns, updateRun } from '../../state/runs';
import { readOpenWorkflowRecord, readOpenWorkflows, writeOpenWorkflows } from '../../state/openWorkflows';
import i18n from '../../i18n';
import { logError } from '../../state/logging';
import { collectLocalInputArtifacts } from '../../utils/workflowFiles';
import { isCuratedTemplateInputArtifact } from '../../localTemplates';
import { getMcpRuntime } from '../../mcp/runtime';
import { toast } from '../../components/ui';
import { normalizeWorkflowPortAliases } from '../../utils/workflowPortCompatibility';
import { browserStorageKey, resolveBrowserStorageScope } from '../../utils/browserStorageScope';
import { createWorkflowId } from '../../utils/workflowId';
import { usableEdges, withEdgeIds } from '../../utils/workflowEdges';

/** A workflow held open in a tab. Every entry path assigns it an id. */
export type OpenWorkflow = Workflow & { id: string };

function isUsableNode(node: Workflow['nodes'][number] | null | undefined): boolean {
  return Boolean(node && typeof node.id === 'string');
}

/**
 * Bring a workflow into the shape every tab holds. A workflow that already has
 * that shape comes back as the same object, and unchanged nodes and edges keep
 * their arrays, so an edit elsewhere does not invalidate every memo keyed on
 * them.
 */
export function normalizeWorkflow(wf: Workflow): OpenWorkflow {
  const id = wf.id || createWorkflowId();
  const nodes = !Array.isArray(wf.nodes) ? []
    : wf.nodes.every(isUsableNode) ? wf.nodes : wf.nodes.filter(isUsableNode);
  const edges = withEdgeIds(usableEdges(wf));
  const parameters = Array.isArray(wf.parameters) ? wf.parameters : [];
  const unchanged = id === wf.id && nodes === wf.nodes && edges === wf.edges && parameters === wf.parameters;
  return normalizeWorkflowPortAliases<OpenWorkflow>(unchanged ? wf as OpenWorkflow : { ...wf, id, nodes, edges, parameters });
}

function emptyWorkflow(): OpenWorkflow {
  return {
    id: createWorkflowId(), version: '2.0', app: 'bionodulo', name: i18n.t('common.untitled'), description: '',
    nodes: [], edges: [], groups: [], outputs: {}, parameters: [],
  };
}

// Tabs the user is not editing keep their object identity across updates, so
// their keys are computed once rather than on every edit of another tab.
const saveKeyCache = new WeakMap<Workflow, string>();

/** Stable key of exactly what saveCloudWorkflow PUTs. Used to skip the
 * redundant re-save of a workflow that was just created and never edited. */
function workflowSaveKey(wf: Workflow): string {
  let key = saveKeyCache.get(wf);
  if (key === undefined) {
    key = JSON.stringify({
      name: wf.name || 'Untitled',
      description: wf.description || null,
      definition: workflowDefinition(wf),
    });
    saveKeyCache.set(wf, key);
  }
  return key;
}

const LOCAL_WORKFLOWS_KEY = 'bionodulo.local.workflows';
const CLOUD_DRAFTS_KEY = 'bionodulo.cloud.drafts';

function cloudScopeId(userId?: string, teamId?: string): string | null {
  if (!userId || !teamId) return null;
  const encode = (id: string) => encodeURIComponent(id).replace(/\./g, '%2E');
  return `${encode(userId)}.${encode(teamId)}`;
}
type CloudSaveState = { key: string; phase: 'pending' | 'saving' | 'error' | 'creating'; conflict?: boolean };
type ParkedCloudSession = {
  workflows: OpenWorkflow[]; activeIndex: number; serverIds: Set<string>;
  pristine: Map<string, string>; saved: Map<string, string>;
  saveStates: Record<string, CloudSaveState>; restored: boolean; loaded: boolean;
  tabRecordReady: boolean; loadError: boolean; createdIds: Map<string, string>;
  closedDraftIds: Set<string>;
};

function createRequestId(): string {
  if (typeof crypto !== 'undefined' && crypto.randomUUID) return crypto.randomUUID();
  // The API accepts an RFC 4122 UUID even on insecure local development hosts.
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, digit => {
    const random = Math.floor(Math.random() * 16);
    return (digit === 'x' ? random : (random & 3) | 8).toString(16);
  });
}

function isSubstantiveDraft(wf: Workflow): boolean {
  return Boolean(wf.cloudPending || wf.nodes?.length || wf.edges?.length || wf.groups?.length
    || wf.parameters?.length || wf.description?.trim() || wf.name !== i18n.t('common.untitled'));
}

function readCloudDrafts(storageKey: string | null): OpenWorkflow[] {
  if (!storageKey) return [];
  try {
    const parsed = JSON.parse(localStorage.getItem(storageKey) || '[]') as unknown;
    if (!Array.isArray(parsed)) return [];
    return parsed.filter((value): value is Workflow => Boolean(value && typeof value === 'object'
      && typeof value.id === 'string' && Array.isArray(value.nodes) && Array.isArray(value.edges)))
      .map(normalizeWorkflow);
  } catch { return []; }
}

// The drafts last written per storage key. Tabs keep their object identity
// until edited, so an edit of a server-backed tab, which is not a draft, finds
// the same drafts and skips serialising them again. The stored text is checked
// too, so a write by anything else is never mistaken for ours.
const lastDraftWrites = new Map<string, { drafts: readonly Workflow[]; json: string }>();

function sameItems<T>(a: readonly T[], b: readonly T[]): boolean {
  return a.length === b.length && a.every((item, index) => item === b[index]);
}

function writeCloudDrafts(storageKey: string | null, drafts: Workflow[]): boolean {
  if (!storageKey) return false;
  try {
    const last = lastDraftWrites.get(storageKey);
    if (last && sameItems(last.drafts, drafts) && localStorage.getItem(storageKey) === last.json) return true;
    const json = JSON.stringify(drafts);
    localStorage.setItem(storageKey, json);
    lastDraftWrites.set(storageKey, { drafts, json });
    return true;
  } catch (err) {
    logError('cloud.workflows.drafts', err);
    return false;
  }
}

const RUN_TARGETS_KEY = 'bionodulo.cloud.runTargets';
const MAX_RUN_TARGETS = 200;
/**
 * The cloud row behind a local workflow, for one account and team: the row and
 * the revision this desktop last wrote, or the creation key of a POST whose
 * response was never seen (replaying it resolves the same row).
 */
type RunTargetRow = { cloudId: string; updatedAt: string } | { requestId: string };
type RunTarget = { userId: string; teamId: string } & RunTargetRow;

function runTargetKey(owner: CloudWriteContext, localId: string): string {
  return [owner.expectedTeamId, owner.expectedUserId, localId].map(encodeURIComponent).join('/');
}

function readRunTargets(storageKey: string | null): Record<string, RunTarget> {
  if (!storageKey) return {};
  const text = (value: unknown): value is string => typeof value === 'string' && value !== '';
  try {
    const parsed = JSON.parse(localStorage.getItem(storageKey) || '{}') as unknown;
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return {};
    const targets: Record<string, RunTarget> = {};
    // Entries without an owner or a revision were written before rows were
    // checked; they cannot prove a row unchanged, so they are dropped.
    for (const [key, value] of Object.entries(parsed as Record<string, unknown>)) {
      const target = (value ?? {}) as Partial<Record<'userId' | 'teamId' | 'cloudId' | 'updatedAt' | 'requestId', unknown>>;
      if (!text(target.userId) || !text(target.teamId)) continue;
      const owner = { userId: target.userId, teamId: target.teamId };
      if (text(target.cloudId) && text(target.updatedAt)) {
        targets[key] = { ...owner, cloudId: target.cloudId, updatedAt: target.updatedAt };
      } else if (text(target.requestId)) {
        targets[key] = { ...owner, requestId: target.requestId };
      }
    }
    return targets;
  } catch { return {}; }
}

function writeRunTarget(storageKey: string | null, key: string, target: RunTarget | null): void {
  if (!storageKey) return;
  const targets = readRunTargets(storageKey);
  delete targets[key];
  if (target) targets[key] = target;
  // Insertion order is recency order; keep the newest entries.
  const kept = Object.fromEntries(Object.entries(targets).slice(-MAX_RUN_TARGETS));
  try {
    localStorage.setItem(storageKey, JSON.stringify(kept));
  } catch (err) {
    logError('cloud.run.targets', err);
  }
}

/** The signed-in account and team. The desktop's config has none, so it asks the website. */
async function runOnCloudOwner(writeContext: CloudWriteContext | null): Promise<CloudWriteContext> {
  if (writeContext) return writeContext;
  const me = await getCurrentUser();
  if (!me?.id || !me.team?.id) throw new Error('Cloud account unavailable');
  return { expectedUserId: me.id, expectedTeamId: me.team.id };
}

function sameInstant(a: string | undefined, b: string | undefined): boolean {
  return Boolean(a && b) && Date.parse(a!) === Date.parse(b!);
}

/**
 * Desktop "Run on Cloud": update the cloud workflow this local workflow ran as
 * before, or create it once. The update names the revision this desktop wrote,
 * so a row that was edited or renamed in the cloud since then is left as it is
 * and a new row is created instead; so is a row that no longer exists. Rows
 * are remembered per account and team, and every write names that account and
 * team, so the website refuses it if the sign-in changed meanwhile.
 */
async function persistRunOnCloudTarget(
  wf: Workflow, writeContext: CloudWriteContext | null, storageKey: string | null,
): Promise<string> {
  const owner = await runOnCloudOwner(writeContext);
  const key = wf.id ? runTargetKey(owner, wf.id) : null;
  const remember = (row: RunTargetRow | null) => {
    if (key) writeRunTarget(storageKey, key, row && { userId: owner.expectedUserId, teamId: owner.expectedTeamId, ...row });
  };
  const rememberRow = (row: WorkflowRow) => remember(row.updatedAt ? { cloudId: row.id, updatedAt: row.updatedAt } : null);
  const update = async (cloudId: string, expectedUpdatedAt: string) => {
    rememberRow(await saveCloudWorkflow({ ...wf, id: cloudId }, { ...owner, expectedUpdatedAt }));
    return cloudId;
  };
  const create = async (requestId: string) => {
    remember({ requestId });
    const row = await createCloudWorkflowRow(wf.name || i18n.t('common.untitled'), {
      clientRequestId: requestId, workflow: wf, ...owner,
    });
    if (!row.id) throw new Error('Cloud workflow has no ID');
    return row;
  };

  const target = key ? readRunTargets(storageKey)[key] : undefined;
  if (target && 'cloudId' in target) {
    try {
      return await update(target.cloudId, target.updatedAt);
    } catch (err) {
      // 404: deleted. 409: changed in the cloud since this desktop wrote it.
      if (!(err instanceof WebsiteApiError && (err.status === 404 || err.status === 409))) throw err;
      remember(null);
    }
  }
  if (target && 'requestId' in target) {
    // A replay returns the row as it is now, not this definition. It takes
    // this definition only if nothing changed it since it was created.
    const replayed = await create(target.requestId);
    if (sameInstant(replayed.createdAt, replayed.updatedAt)) return update(replayed.id, replayed.updatedAt!);
  }
  const created = await create(createRequestId());
  rememberRow(created);
  return created.id;
}

/**
 * Tabs are told apart by id (closing, keys, run targets), so an id may be open
 * once. Earlier versions could store two tabs with one id; the later ones get
 * a fresh id.
 */
function withDistinctIds(workflows: OpenWorkflow[]): OpenWorkflow[] {
  const seen = new Set<string>();
  return workflows.map(wf => {
    const distinct = seen.has(wf.id) ? { ...wf, id: createWorkflowId() } : wf;
    seen.add(distinct.id);
    return distinct;
  });
}

function loadLocalWorkflows(): { workflows: OpenWorkflow[]; activeIndex: number } {
  try {
    const raw = localStorage.getItem(LOCAL_WORKFLOWS_KEY);
    if (!raw) return { workflows: [emptyWorkflow()], activeIndex: 0 };
    const parsed = JSON.parse(raw) as { workflows?: Workflow[]; activeIndex?: number };
    const workflows = Array.isArray(parsed.workflows)
      ? withDistinctIds(parsed.workflows.map(normalizeWorkflow).filter(wf => Array.isArray(wf.nodes) && Array.isArray(wf.edges)))
      : [];
    if (workflows.length === 0) return { workflows: [emptyWorkflow()], activeIndex: 0 };
    const activeIndex = Math.max(0, Math.min(parsed.activeIndex ?? 0, workflows.length - 1));
    return { workflows, activeIndex };
  } catch {
    return { workflows: [emptyWorkflow()], activeIndex: 0 };
  }
}

// Every write path into the tab state normalises, so it is stored as it is.
function saveLocalWorkflows(workflows: OpenWorkflow[], activeIndex: number) {
  try {
    localStorage.setItem(LOCAL_WORKFLOWS_KEY, JSON.stringify({
      version: 1,
      savedAt: new Date().toISOString(),
      activeIndex,
      workflows,
    }));
  } catch {
    // Browser storage can be unavailable in private mode or quota exhaustion.
  }
}

export function useWorkflow() {
  const initial = useState(() => getMcpRuntime() ? { workflows: [emptyWorkflow()], activeIndex: 0 } : loadLocalWorkflows())[0];
  const initialLocalKeys = useRef(new Map(initial.workflows.map(wf => [wf.id, workflowSaveKey(wf)])));
  const [workflows, setWorkflows] = useState<OpenWorkflow[]>(initial.workflows);
  const [activeIndex, setActiveIndexState] = useState(initial.activeIndex);
  const selectionEpochRef = useRef(0);
  const setActiveIndex = useCallback((next: SetStateAction<number>) => {
    selectionEpochRef.current += 1;
    setActiveIndexState(next);
  }, []);
  const activeWorkflowIdRef = useRef(workflows[activeIndex]?.id);
  activeWorkflowIdRef.current = workflows[activeIndex]?.id;
  const [validation, setValidation] = useState<{ valid: boolean; errors: string[] }>({ valid: true, errors: [] });
  const [resolveReport, setResolveReport] = useState<ResolveReport | null>(null);
  const resolveRequestIdRef = useRef(0);
  const validateRequestIdRef = useRef(0);

  const clearResolveReport = useCallback(() => {
    setResolveReport(null);
  }, []);

  // Shared cloud editor: persist workflows to the website DB instead of
  // localStorage, and submit runs to the cloud Batch runner. Gated on
  // editorMode (from /api/config); default off = unchanged local behaviour.
  const cloudConfig = useAtomValue(cloudConfigAtom);
  const editorMode = Boolean(cloudConfig?.editorMode);
  const cloudScope = cloudScopeId(cloudConfig?.user?.id, cloudConfig?.team?.id);
  const cloudDraftKey = cloudScope ? `${CLOUD_DRAFTS_KEY}.${cloudScope}` : null;
  const runTargetsKey = browserStorageKey(RUN_TARGETS_KEY, resolveBrowserStorageScope(cloudConfig));
  const cloudWriteContextRef = useRef<CloudWriteContext | null>(null);
  cloudWriteContextRef.current = cloudConfig?.user?.id && cloudConfig?.team?.id ? {
    expectedUserId: cloudConfig.user.id,
    expectedTeamId: cloudConfig.team.id,
  } : null;
  const cloudScopeRef = useRef(cloudDraftKey);
  const cloudConfigScopeRef = useRef(cloudDraftKey);
  cloudConfigScopeRef.current = cloudDraftKey;
  const cloudScopeChanging = cloudScopeRef.current !== cloudDraftKey;
  const generationRef = useRef({ owner: editorMode ? cloudDraftKey : null, value: 0 });
  const generationOwner = editorMode ? cloudDraftKey : null;
  if (generationRef.current.owner !== generationOwner) {
    generationRef.current = { owner: generationOwner, value: generationRef.current.value + 1 };
  }
  const cloudGeneration = generationRef.current.value;
  const mountedRef = useRef(true);
  useLayoutEffect(() => {
    mountedRef.current = true;
    return () => { mountedRef.current = false; };
  }, []);
  const isCurrentCloudGeneration = useCallback((generation: number, scope: string | null) => (
    mountedRef.current && generationRef.current.value === generation
    && cloudScopeRef.current === scope && cloudConfigScopeRef.current === scope
  ), []);
  const parkedCloudSessions = useRef(new Map<string, ParkedCloudSession>());
  const hiddenWorkflow = useRef(emptyWorkflow());
  // started = dedups the load; loaded = true ONLY after the DB workflow is set,
  // so the debounced save never fires against the stale local placeholder
  // (which has a client id the DB doesn't know → 404).
  const cloudLoadStartedRef = useRef(false);
  const cloudLoadedRef = useRef(false);
  const cloudTabRecordReadyRef = useRef(false);
  // State, not just the ref: the effect that records open tabs has to re-run
  // when restoration finishes, and a ref assignment does not schedule a render.
  const [cloudRestored, setCloudRestored] = useState(false);
  const [cloudLoadError, setCloudLoadError] = useState(false);
  const cloudServerIdsRef = useRef(new Set<string>());
  const cloudSaveTimers = useRef(new Map<string, ReturnType<typeof setTimeout>>());
  const cloudScheduledKeys = useRef(new Map<string, string>());
  const cloudSavedKeys = useRef(new Map<string, string>());
  const cloudQueuedKeys = useRef(new Map<string, string>());
  const cloudSaveChains = useRef(new Map<string, Promise<void>>());
  const cloudLatestKeys = useRef(new Map<string, string>());
  const cloudCreateRequests = useRef(new Map<string, Promise<void>>());
  const cloudCreateFailed = useRef(new Set<string>());
  const cloudCreatedIds = useRef(new Map<string, string>());
  const cloudClosedDraftIds = useRef(new Set<string>());
  const [cloudSaveStates, setCloudSaveStates] = useState<Record<string, CloudSaveState>>({});
  // Exact confirmed server payload, initially from loading/creating the row.
  // Advance it after every successful PUT so an Undo to an older initial
  // snapshot is dirty after another revision has been saved.
  const cloudPristineRef = useRef(new Map<string, string>());

  // Local persistence (skipped in cloud editor mode).
  useEffect(() => {
    if (editorMode) return;
    saveLocalWorkflows(workflows, activeIndex);
  }, [workflows, activeIndex, editorMode]);

  useLayoutEffect(() => {
    if (!editorMode || !cloudScopeChanging) return;
    const previousScope = cloudScopeRef.current;
    const drafts = workflows.filter(wf => wf.id && !cloudServerIdsRef.current.has(wf.id)
      && isSubstantiveDraft(wf)
      && (previousScope || initialLocalKeys.current.get(wf.id) !== workflowSaveKey(wf)));
    // Persistence is best effort. Its failure must never expose the old graph
    // in a new scope; the parked session remains recoverable in this page.
    if (previousScope) {
      writeCloudDrafts(previousScope, drafts);
      parkedCloudSessions.current.set(previousScope, {
        workflows, activeIndex, serverIds: new Set(cloudServerIdsRef.current),
        pristine: new Map(cloudPristineRef.current), saved: new Map(cloudSavedKeys.current),
        saveStates: cloudSaveStates, restored: cloudRestored, loaded: cloudLoadedRef.current,
        tabRecordReady: cloudTabRecordReadyRef.current, loadError: cloudLoadError,
        createdIds: new Map(cloudCreatedIds.current), closedDraftIds: new Set(cloudClosedDraftIds.current),
      });
    }
    const parked = cloudDraftKey ? parkedCloudSessions.current.get(cloudDraftKey) : undefined;
    // Only newly imported/edited pre-identity drafts may follow initial account
    // discovery. Unchanged desktop history is never assigned a cloud owner.
    const bootstrapDrafts = !previousScope && cloudDraftKey ? drafts : [];
    if (bootstrapDrafts.length) writeCloudDrafts(cloudDraftKey, bootstrapDrafts);
    cloudScopeRef.current = cloudDraftKey;
    for (const timer of cloudSaveTimers.current.values()) clearTimeout(timer);
    cloudSaveTimers.current.clear();
    cloudScheduledKeys.current.clear();
    cloudQueuedKeys.current.clear();
    cloudSaveChains.current.clear();
    cloudLatestKeys.current.clear();
    cloudCreateRequests.current.clear();
    cloudCreateFailed.current.clear();
    cloudSavedKeys.current = new Map(parked?.saved);
    cloudServerIdsRef.current = new Set(parked?.serverIds);
    cloudPristineRef.current = new Map(parked?.pristine);
    cloudCreatedIds.current = new Map(parked?.createdIds);
    cloudClosedDraftIds.current = new Set(parked?.closedDraftIds);
    cloudLoadStartedRef.current = Boolean(parked?.restored);
    cloudLoadedRef.current = Boolean(parked?.loaded);
    cloudTabRecordReadyRef.current = Boolean(parked?.tabRecordReady);
    const recovered = parked?.workflows ?? (bootstrapDrafts.length ? bootstrapDrafts : [emptyWorkflow()]);
    const saveStates = { ...parked?.saveStates };
    for (const wf of recovered) {
      if (!wf.id) continue;
      const key = workflowSaveKey(wf);
      const serverBacked = cloudServerIdsRef.current.has(wf.id);
      if ((!serverBacked && isSubstantiveDraft(wf)) || (serverBacked
        && cloudPristineRef.current.get(wf.id) !== key && cloudSavedKeys.current.get(wf.id) !== key)) {
        saveStates[wf.id] = { key, phase: 'error' };
        if (!serverBacked && parked) cloudCreateFailed.current.add(wf.id);
      }
    }
    setCloudSaveStates(saveStates);
    setCloudRestored(Boolean(parked?.restored));
    setCloudLoadError(Boolean(parked?.loadError));
    setValidation({ valid: true, errors: [] });
    validateRequestIdRef.current += 1;
    setResolveReport(null);
    resolveRequestIdRef.current += 1;
    setWorkflows(recovered);
    setActiveIndexState(Math.max(0, Math.min(parked?.activeIndex ?? 0, recovered.length - 1)));
  }, [editorMode, cloudDraftKey, cloudScopeChanging, workflows, activeIndex, cloudSaveStates, cloudRestored, cloudLoadError]);

  // Cloud load: on first entry to editor mode, open the team's recent workflows
  // as tabs (the deep-linked one focused first). Workflows are managed in-app via
  // tabs now, so we hydrate several rather than a single one.
  useEffect(() => {
    if (!editorMode || !cloudScope || cloudScopeChanging || cloudLoadStartedRef.current) return;
    cloudLoadStartedRef.current = true;
    const idsAtRestoreStart = new Set(workflows.map(wf => wf.id));
    const selectionAtRestoreStart = selectionEpochRef.current;
    const persistedDrafts = readCloudDrafts(cloudDraftKey);
    const persistedIds = new Set(persistedDrafts.map(wf => wf.id));
    const savedDrafts = [...persistedDrafts, ...workflows.filter(wf => wf.cloudRequestId
      && !cloudServerIdsRef.current.has(wf.id!) && !persistedIds.has(wf.id))];
    (async () => {
      try {
        const requested = getMcpRuntime()?.initialContext?.workflow_id ||
          (typeof window !== 'undefined'
            ? new URLSearchParams(window.location.search).get('workflow')
            : null);

        const list = await listCloudWorkflows();
        if (!isCurrentCloudGeneration(cloudGeneration, cloudDraftKey)) return;
        const known = new Set(list.map(summary => summary.id));
        const remembered = readOpenWorkflowRecord(cloudScope);

        // Restore exactly the tabs that were open, plus any deep link. Only a
        // browser that has never recorded a set falls back to recent work --
        // otherwise closing a tab would be undone on the next visit.
        const ids: string[] = [];
        if (requested) ids.push(requested);
        if (remembered === null) {
          // A browser that has never recorded a set gets the single most recent
          // workflow, not a wall of them. Opening eight tabs nobody asked for is
          // slow, buries the one that was wanted, and is what made closing tabs
          // feel futile.
          const mostRecent = list[0];
          if (mostRecent && !ids.includes(mostRecent.id)) ids.push(mostRecent.id);
        } else {
          for (const id of remembered.openIds) {
            // Drop anything deleted elsewhere; restoring it would 404.
            if (known.has(id) && !ids.includes(id)) ids.push(id);
          }
        }
        // An empty team opens a local placeholder. Creating a server row here
        // would add another unwanted blank workflow on every visit.
        if (ids.length === 0) {
          setWorkflows(prev => {
            const addedDuringRestore = prev.filter(wf => !idsAtRestoreStart.has(wf.id));
            const seen = new Set(addedDuringRestore.map(wf => wf.id));
            const drafts = savedDrafts.filter(wf => !seen.has(wf.id));
            const next = [...addedDuringRestore, ...drafts];
            setActiveIndexState(Math.max(0, next.length - 1));
            return next.length ? next : [emptyWorkflow()];
          });
          cloudTabRecordReadyRef.current = true;
          setCloudLoadError(false);
          setCloudRestored(true);
          return;
        }

        const loaded = await Promise.all(
          ids.map(id => getCloudWorkflow(id).then(normalizeWorkflow).catch(() => null)),
        );
        if (!isCurrentCloudGeneration(cloudGeneration, cloudDraftKey)) return;
        const tabs = loaded.filter((w): w is OpenWorkflow => w !== null);
        if (tabs.length === 0) {
          // A transient fetch failure must not replace the remembered tabs
          // with the local placeholder on the next visit.
          setWorkflows(prev => {
            const seen = new Set(prev.map(wf => wf.id));
            return [...prev, ...savedDrafts.filter(wf => !seen.has(wf.id))];
          });
          setCloudLoadError(true);
          setCloudRestored(true);
          return;
        }
        // Select the deep-linked workflow by identity, not by position.
        // Failed fetches are dropped from `tabs`, so if the requested one did
        // not load, index 0 is somebody's unrelated recent workflow -- the
        // editor then silently opens the wrong thing and looks like it ignored
        // the link.
        const requestedIndex = requested ? tabs.findIndex(w => w.id === requested) : -1;
        const rememberedIndex = remembered?.activeId ? tabs.findIndex(w => w.id === remembered.activeId) : -1;
        if (requested && requestedIndex === -1) {
          logError(
            'cloud.workflows.deeplink',
            new Error(`Requested workflow ${requested} could not be opened`),
          );
        }
        setWorkflows(prev => {
          // A new tab may have been created while the async restore fetched
          // rows. Preserve it rather than replacing it with the old snapshot.
          const restoredIds = new Set(tabs.map(wf => wf.id));
          const addedDuringRestore = prev.filter(wf => !idsAtRestoreStart.has(wf.id) && !restoredIds.has(wf.id));
          const seen = new Set([...tabs, ...addedDuringRestore].map(wf => wf.id));
          const drafts = savedDrafts.filter(wf => !seen.has(wf.id));
          const next = [...tabs, ...addedDuringRestore, ...drafts];
          const newerSelection = selectionEpochRef.current !== selectionAtRestoreStart
            ? next.findIndex(wf => wf.id === activeWorkflowIdRef.current) : -1;
          // A newer explicit action wins over the initial URL; the URL still
          // takes precedence over the older remembered selection/drafts.
          setActiveIndexState(newerSelection >= 0 ? newerSelection
            : addedDuringRestore.length ? tabs.length + addedDuringRestore.length - 1
              : requestedIndex >= 0 ? requestedIndex
                : drafts.length ? tabs.length + drafts.length - 1
                  : rememberedIndex >= 0 ? rememberedIndex : 0);
          return next;
        });
        for (const wf of tabs) if (wf.id) {
          cloudServerIdsRef.current.add(wf.id);
          cloudPristineRef.current.set(wf.id, workflowSaveKey(wf));
        }
        cloudLoadedRef.current = true;
        cloudTabRecordReadyRef.current = tabs.length === ids.length;
        setCloudLoadError(tabs.length !== ids.length);
        setCloudRestored(true);
      } catch (err) {
        if (!isCurrentCloudGeneration(cloudGeneration, cloudDraftKey)) return;
        logError('cloud.workflows.load', err);
        setWorkflows(prev => {
          const seen = new Set(prev.map(wf => wf.id));
          return [...prev, ...savedDrafts.filter(wf => !seen.has(wf.id))];
        });
        setCloudLoadError(true);
        // Let a DOI import fall back to a local draft if cloud restoration
        // fails; otherwise it remains queued forever behind cloudRestored.
        setCloudRestored(true);
      }
    })();
  }, [editorMode, workflows, cloudDraftKey, cloudScope, cloudScopeChanging, cloudGeneration, isCurrentCloudGeneration]);

  // Remember which tabs are open, so the next visit restores this set and not
  // whatever happens to be recent. Guarded on cloudLoadedRef so the initial
  // placeholder or a partial/failed restore does not overwrite the record.
  // Every edit replaces `workflows`, but the record changes only with the set
  // of open tabs or the selection, so an unchanged record is not rewritten.
  const openTabsRecordRef = useRef<string | null>(null);
  useEffect(() => {
    if (!editorMode || cloudScopeChanging || !cloudRestored || !cloudTabRecordReadyRef.current) return;
    const openIds = workflows.filter(w => w.id && !w.cloudPending && cloudServerIdsRef.current.has(w.id))
      .map(w => w.id as string);
    const selectedId = workflows[activeIndex]?.id ?? null;
    const record = JSON.stringify([cloudScope, openIds, selectedId]);
    if (record === openTabsRecordRef.current) return;
    openTabsRecordRef.current = record;
    writeOpenWorkflows(openIds, cloudScope, selectedId);
  }, [workflows, activeIndex, editorMode, cloudRestored, cloudScopeChanging, cloudScope]);

  // Keep unresolved cloud drafts and their idempotency keys across reloads.
  // Server-backed tabs are recorded separately in openWorkflows.
  useEffect(() => {
    if (!editorMode || cloudScopeChanging || !cloudRestored) return;
    writeCloudDrafts(cloudDraftKey, workflows.filter(wf => wf.id && !cloudServerIdsRef.current.has(wf.id)
      && isSubstantiveDraft(wf)));
  }, [workflows, editorMode, cloudRestored, cloudDraftKey, cloudScopeChanging]);

  const startCloudCreation = useCallback((wf: Workflow, retry = false): Promise<void> | undefined => {
    const tempId = wf.id;
    if (!isCurrentCloudGeneration(cloudGeneration, cloudDraftKey)) return;
    if (!tempId || cloudServerIdsRef.current.has(tempId) || cloudCreatedIds.current.has(tempId)) return;
    const inFlight = cloudCreateRequests.current.get(tempId);
    if (inFlight) return inFlight;
    if (cloudCreateFailed.current.has(tempId) && !retry) return;
    cloudCreateFailed.current.delete(tempId);
    const draft = { ...wf, cloudRequestId: wf.cloudRequestId || createRequestId() };
    // Persist the key and document before POST. If its response is lost or the
    // page reloads, replaying this key resolves the same server row.
    const stored = readCloudDrafts(cloudDraftKey).filter(item => item.id !== tempId);
    if (!writeCloudDrafts(cloudDraftKey, [...stored, draft])) {
      cloudCreateFailed.current.add(tempId);
      setCloudSaveStates(prev => ({ ...prev,
        [tempId]: { key: workflowSaveKey(draft), phase: 'error' },
      }));
      return;
    }
    if (!wf.cloudRequestId) {
      setWorkflows(prev => prev.map(item => item.id === tempId
        ? { ...item, cloudRequestId: draft.cloudRequestId } : item));
    }
    setCloudSaveStates(prev => ({ ...prev,
      [tempId]: { key: workflowSaveKey(draft), phase: 'creating' },
    }));
    const request = createCloudWorkflow(draft.name || i18n.t('common.untitled'), {
      clientRequestId: draft.cloudRequestId!, workflow: draft,
      ...cloudWriteContextRef.current,
    }).then(created => {
      if (!isCurrentCloudGeneration(cloudGeneration, cloudDraftKey)) return;
      const createdId = created.id;
      if (!createdId) throw new Error('Cloud workflow has no ID');
      cloudCreatedIds.current.set(tempId, createdId);
      cloudServerIdsRef.current.add(createdId);
      cloudLoadedRef.current = true;
      cloudPristineRef.current.set(createdId, workflowSaveKey(created));
      setCloudLoadError(false);
      setWorkflows(prev => {
        const draftIndex = prev.findIndex(item => item.id === tempId);
        if (draftIndex < 0) return prev;
        const latestDraft = { ...prev[draftIndex], id: createdId,
          cloudPending: false, cloudRequestId: undefined };
        const existingIndex = prev.findIndex(item => item.id === createdId);
        if (existingIndex < 0) return prev.map((item, index) => index === draftIndex ? latestDraft : item);
        const existingAfterRemoval = existingIndex > draftIndex ? existingIndex - 1 : existingIndex;
        const next = prev.filter((_, index) => index !== draftIndex);
        next[existingAfterRemoval] = latestDraft;
        setActiveIndex(current => current === draftIndex ? existingAfterRemoval
          : current > draftIndex ? current - 1 : current);
        return next;
      });
      setCloudSaveStates(prev => {
        if (!prev[tempId]) return prev;
        const next = { ...prev };
        delete next[tempId];
        return next;
      });
      if (!cloudTabRecordReadyRef.current && !cloudClosedDraftIds.current.has(tempId)) {
        const selectedId = activeWorkflowIdRef.current === tempId ? createdId : activeWorkflowIdRef.current;
        writeOpenWorkflows([...(readOpenWorkflows(cloudScope) || []), createdId], cloudScope, selectedId ?? null);
        openTabsRecordRef.current = null;
      }
    }).catch(err => {
      if (!isCurrentCloudGeneration(cloudGeneration, cloudDraftKey)) return;
      cloudCreateFailed.current.add(tempId);
      logError('cloud.workflows.createDraft', err);
      setCloudSaveStates(prev => ({ ...prev,
        [tempId]: { key: workflowSaveKey(draft), phase: 'error' },
      }));
    }).finally(() => {
      if (isCurrentCloudGeneration(cloudGeneration, cloudDraftKey)
        && cloudCreateRequests.current.get(tempId) === request) cloudCreateRequests.current.delete(tempId);
    });
    cloudCreateRequests.current.set(tempId, request);
    return request;
  }, [cloudDraftKey, cloudScope, cloudGeneration, isCurrentCloudGeneration, setActiveIndex]);

  const scheduleCloudSave = useCallback((wf: Workflow, immediate = false) => {
    if (!isCurrentCloudGeneration(cloudGeneration, cloudDraftKey)) return;
    const id = wf.id;
    if (!id || wf.cloudPending) return;
    const key = workflowSaveKey(wf);
    const scopeAtSchedule = cloudScopeRef.current;
    const generationAtSchedule = cloudGeneration;
    const writeContext = cloudWriteContextRef.current;
    cloudLatestKeys.current.set(id, key);
    const oldTimer = cloudSaveTimers.current.get(id);
    if (oldTimer) clearTimeout(oldTimer);
    cloudSaveTimers.current.delete(id);
    cloudScheduledKeys.current.delete(id);
    setCloudSaveStates(prev => prev[id]?.key === key && prev[id].phase === 'pending'
      ? prev : { ...prev, [id]: { key, phase: 'pending' } });
    cloudScheduledKeys.current.set(id, key);
    cloudSaveTimers.current.set(id, setTimeout(() => {
      cloudSaveTimers.current.delete(id);
      cloudScheduledKeys.current.delete(id);
      cloudQueuedKeys.current.set(id, key);
      const previous = cloudSaveChains.current.get(id) ?? Promise.resolve();
      const next = previous.then(async () => {
        if (!isCurrentCloudGeneration(generationAtSchedule, scopeAtSchedule)) return;
        if (cloudLatestKeys.current.get(id) === key) {
          setCloudSaveStates(prev => prev[id]?.key === key
            ? { ...prev, [id]: { key, phase: 'saving' } } : prev);
        }
        try {
          if (!writeContext) throw new Error('Cloud write identity unavailable');
          await saveCloudWorkflow(wf, writeContext);
          if (!isCurrentCloudGeneration(generationAtSchedule, scopeAtSchedule)) return;
          cloudPristineRef.current.set(id, key);
          cloudSavedKeys.current.set(id, key);
          if (cloudLatestKeys.current.get(id) === key) {
            setCloudSaveStates(prev => {
              if (prev[id]?.key !== key) return prev;
              const nextStates = { ...prev };
              delete nextStates[id];
              return nextStates;
            });
          }
        } catch (err) {
          if (!isCurrentCloudGeneration(generationAtSchedule, scopeAtSchedule)) return;
          logError('cloud.workflows.save', err);
          if (cloudLatestKeys.current.get(id) === key) {
            setCloudSaveStates(prev => prev[id]?.key === key
              ? { ...prev, [id]: { key, phase: 'error' } } : prev);
          }
        } finally {
          if (isCurrentCloudGeneration(generationAtSchedule, scopeAtSchedule)
            && cloudQueuedKeys.current.get(id) === key) cloudQueuedKeys.current.delete(id);
        }
      });
      cloudSaveChains.current.set(id, next);
    }, immediate ? 0 : 1200));
  }, [cloudGeneration, cloudDraftKey, isCurrentCloudGeneration]);

  // Cloud save: debounce each tab independently. Switching tabs must not
  // cancel the previous tab's pending save, and writes for one tab finish in
  // edit order even if a slower request overlaps the next debounce.
  useEffect(() => {
    if (!editorMode || cloudScopeChanging) return;
    const visibleIds = new Set(workflows.map(wf => wf.id).filter((id): id is string => Boolean(id)));
    setCloudSaveStates(prev => {
      const stale = Object.keys(prev).filter(id => !visibleIds.has(id));
      if (stale.length === 0) return prev;
      const nextStates = { ...prev };
      for (const id of stale) delete nextStates[id];
      return nextStates;
    });
    for (const wf of workflows) {
      if (!wf.id) continue;
      const id = wf.id;
      const key = workflowSaveKey(wf);
      if (!cloudServerIdsRef.current.has(id)) {
        if (cloudRestored && isSubstantiveDraft(wf)) {
          if (cloudCreateFailed.current.has(id)) {
            setCloudSaveStates(prev => prev[id]?.phase === 'error' ? prev
              : { ...prev, [id]: { key, phase: 'error' } });
          } else {
            startCloudCreation(wf);
          }
        }
        continue;
      }
      // cloudPending = row still being created server-side; its temp id would 404.
      if (wf.cloudPending) continue;
      if (!cloudLoadedRef.current) continue;
      cloudLatestKeys.current.set(id, key);
      if (cloudScheduledKeys.current.get(id) !== key) {
        const previousTimer = cloudSaveTimers.current.get(id);
        if (previousTimer) clearTimeout(previousTimer);
        cloudSaveTimers.current.delete(id);
        cloudScheduledKeys.current.delete(id);
      }
      if (((cloudPristineRef.current.get(id) === key || cloudSavedKeys.current.get(id) === key)
        && !cloudQueuedKeys.current.has(id))
        || cloudScheduledKeys.current.get(id) === key || cloudQueuedKeys.current.get(id) === key) {
        if (!cloudQueuedKeys.current.has(id) && cloudScheduledKeys.current.get(id) !== key) {
          setCloudSaveStates(prev => {
            if (!prev[id] || prev[id].key === key) return prev;
            const nextStates = { ...prev };
            delete nextStates[id];
            return nextStates;
          });
        }
        continue;
      }
      // Failed saves wait for an explicit retry; unrelated renders must not
      // silently clear the error or start an unbounded retry loop.
      if (cloudSaveStates[id]?.key === key && cloudSaveStates[id].phase === 'error') continue;
      scheduleCloudSave(wf);
    }
  }, [workflows, editorMode, cloudScopeChanging, cloudRestored, cloudSaveStates, scheduleCloudSave, startCloudCreation]);

  const retryCloudSave = useCallback((id: string) => {
    if (!isCurrentCloudGeneration(cloudGeneration, cloudDraftKey)) return;
    const wf = workflows.find(item => item.id === id);
    if (!wf) return;
    if (cloudScopeChanging) {
      setWorkflows(previous => [...previous]);
      return;
    }
    if (cloudServerIdsRef.current.has(id)) scheduleCloudSave(wf, true);
    else void startCloudCreation(wf, true);
  }, [workflows, cloudScopeChanging, scheduleCloudSave, startCloudCreation, cloudGeneration, cloudDraftKey, isCurrentCloudGeneration]);

  const activeWorkflow = workflows[activeIndex] || emptyWorkflow();
  const currentWorkflows = useRef(workflows);
  currentWorkflows.current = workflows;
  // Ids given to tabs added since the last render, which `workflows` does not
  // list yet: two imports in one event must not share an id either.
  const addedTabIds = useRef(new Set<string>());
  useLayoutEffect(() => { addedTabIds.current.clear(); }, [workflows]);

  // Host edits use the same persisted cloud workflow. Adopt newer revisions
  // only when this tab is clean; protect an edited draft and its save baseline.
  useEffect(() => {
    const runtime = getMcpRuntime();
    const id = activeWorkflow.id;
    if (!runtime || !cloudRestored || !id || !cloudServerIdsRef.current.has(id)) return;
    const teamId = runtime.teamId;
    let stopped = false, pending = false;
    const adopt = (row: WorkflowRow) => {
      if (stopped || !isCurrentCloudGeneration(cloudGeneration, cloudDraftKey) || runtime.teamId !== teamId) return;
      if (!row.updatedAt || row.id !== id) throw new Error('Invalid cloud workflow revision');
      const remote = normalizeWorkflow(rowToWorkflow(row));
      const key = workflowSaveKey(remote);
      const timer = cloudSaveTimers.current.get(id);
      if (timer) clearTimeout(timer);
      cloudSaveTimers.current.delete(id);
      cloudScheduledKeys.current.delete(id);
      cloudLatestKeys.current.set(id, key);
      cloudPristineRef.current.set(id, key);
      cloudSavedKeys.current.set(id, key);
      runtime.acceptRevision(id, row.updatedAt);
      setWorkflows(previous => previous.map(wf => wf.id === id ? remote : wf));
      setCloudSaveStates(previous => { const next = { ...previous }; delete next[id]; return next; });
      toast.dismiss(`cloud-save-${id}`);
    };
    const poll = async () => {
      if (stopped || pending || document.visibilityState === 'hidden') return;
      const baseline = runtime.revisions.get(id);
      if (!baseline) return;
      pending = true;
      try {
        const row = await runtime.host.tool<WorkflowRow>('get_workflow', { workflow_id: id, team_id: teamId });
        if (stopped || !isCurrentCloudGeneration(cloudGeneration, cloudDraftKey) || runtime.teamId !== teamId || runtime.revisions.get(id) !== baseline || row.updatedAt === baseline
          || Date.parse(row.updatedAt || '') < Date.parse(baseline)) return;
        const current = currentWorkflows.current.find(wf => wf.id === id);
        if (!current) return;
        const key = workflowSaveKey(current);
        const dirty = (cloudPristineRef.current.get(id) !== key && cloudSavedKeys.current.get(id) !== key)
          || cloudQueuedKeys.current.has(id);
        if (!dirty) { adopt(row); return; }
        const timer = cloudSaveTimers.current.get(id);
        if (timer) clearTimeout(timer);
        cloudSaveTimers.current.delete(id);
        cloudScheduledKeys.current.delete(id);
        setCloudSaveStates(previous => previous[id]?.conflict && previous[id]?.key === key ? previous : { ...previous, [id]: { key, phase: 'error', conflict: true } });
        toast.show({ id: `cloud-save-${id}`, title: 'Cloud workflow changed',
          message: 'The host or another editor saved a newer revision. Your draft is preserved. Export it or load the latest version before continuing.',
          tone: 'warning', duration: 0, actions: [{ label: 'Load latest', onClick: () => {
            void runtime.host.tool<WorkflowRow>('get_workflow', { workflow_id: id, team_id: teamId }).then(adopt).catch(error => {
              logError('mcp.workflow.reload', error);
              toast.error('Could not load the latest cloud workflow', { message: error instanceof Error ? error.message : 'Try again. Your draft is preserved.' });
            });
          } }],
        });
      } catch (error) { logError('mcp.workflow.poll', error); }
      finally { pending = false; }
    };
    const timer = window.setInterval(() => { void poll(); }, 8_000);
    document.addEventListener('visibilitychange', poll);
    return () => { stopped = true; window.clearInterval(timer); document.removeEventListener('visibilitychange', poll); };
  }, [activeWorkflow.id, cloudRestored, cloudGeneration, cloudDraftKey, isCurrentCloudGeneration]);

  const setWorkflow = useCallback((index: number, updater: (w: Workflow) => Workflow) => {
    setWorkflows(prev => prev.map((w, i) => i === index ? normalizeWorkflow(updater(w)) : w));
  }, []);

  const updateWorkflow = useCallback((index: number, partial: Partial<Workflow>) => {
    setWorkflows(prev => prev.map((w, i) => i === index ? normalizeWorkflow({ ...w, ...partial }) : w));
  }, []);

  const addTab = useCallback(() => {
    setWorkflows(prev => {
      setActiveIndex(prev.length);
      return [...prev, emptyWorkflow()];
    });
  }, [setActiveIndex]);

  const addWorkflow = useCallback((wf: Workflow): string => {
    // Imported JSON can carry an existing server id, while converters can
    // assign the same placeholder id to repeated imports. Every cloud copy
    // needs its own client tab id until POST returns its distinct server id.
    // A local tab keeps its id (runs and recents refer to it) unless that id is
    // already open: the same file opened twice, or two converter imports.
    const taken = !wf.id || addedTabIds.current.has(wf.id)
      || currentWorkflows.current.some(open => open.id === wf.id);
    const added = normalizeWorkflow(editorMode ? { ...wf, id: createWorkflowId(),
      cloudPending: false, cloudRequestId: createRequestId() } : taken ? { ...wf, id: createWorkflowId() } : wf);
    addedTabIds.current.add(added.id);
    setWorkflows(prev => {
      setActiveIndex(prev.length);
      return [...prev, added];
    });
    return added.id;
  }, [editorMode, setActiveIndex]);

  const addCloudWorkflow = useCallback((wf: Workflow) => {
    if (!wf.id) throw new Error('A cloud workflow must have a server ID');
    cloudServerIdsRef.current.add(wf.id);
    cloudLoadedRef.current = true;
    setWorkflows(prev => {
      setActiveIndex(prev.length);
      return [...prev, normalizeWorkflow(wf)];
    });
  }, [setActiveIndex]);

  // Open a DB-backed cloud workflow as a tab. If it's already open, just focus
  // it; otherwise fetch it and append a tab. No-op outside editor mode.
  const openCloudWorkflow = useCallback(async (id: string): Promise<boolean> => {
    if (!editorMode || !id || !isCurrentCloudGeneration(cloudGeneration, cloudDraftKey)) return false;
    const already = currentWorkflows.current.findIndex(w => w.id === id);
    if (already >= 0) {
      setActiveIndex(already);
      return true;
    }
    try {
      const wf = normalizeWorkflow(await getCloudWorkflow(id));
      if (!isCurrentCloudGeneration(cloudGeneration, cloudDraftKey)) return false;
      cloudPristineRef.current.set(id, workflowSaveKey(wf));
      cloudServerIdsRef.current.add(id);
      cloudLoadedRef.current = true;
      setCloudLoadError(false);
      setWorkflows(prev => {
        const existing = prev.findIndex(w => w.id === id);
        if (existing >= 0) { setActiveIndex(existing); return prev; }
        setActiveIndex(prev.length);
        return [...prev, wf];
      });
      return true;
    } catch (err) {
      if (!isCurrentCloudGeneration(cloudGeneration, cloudDraftKey)) return false;
      logError('cloud.workflows.open', err);
      return false;
    }
  }, [editorMode, cloudGeneration, cloudDraftKey, isCurrentCloudGeneration, setActiveIndex]);

  // Create a fresh cloud workflow and open it as a new tab. The tab appears
  // IMMEDIATELY with a temp id (cloudPending) — the server round trip then
  // swaps in the real id while keeping any edits made in the meantime. This is
  // what makes new tabs feel instant in the cloud editor; the old flow awaited
  // POST + GET serially before the tab rendered at all.
  const newCloudWorkflow = useCallback(async () => {
    if (!editorMode || !isCurrentCloudGeneration(cloudGeneration, cloudDraftKey)) return;
    const placeholder: OpenWorkflow = { ...emptyWorkflow(), cloudPending: true,
      cloudRequestId: createRequestId() };
    // A fast POST can settle before React commits the placeholder render.
    // Preserve its selection when the partial-restore fallback records its ID.
    activeWorkflowIdRef.current = placeholder.id;
    setWorkflows(prev => {
      setActiveIndex(prev.length);
      return [...prev, placeholder];
    });
    await startCloudCreation(placeholder);
  }, [editorMode, startCloudCreation, cloudGeneration, cloudDraftKey, isCurrentCloudGeneration, setActiveIndex]);

  // Close several tabs in one update. Indices shift after every removal, so
  // tabs are identified by id, and the active workflow stays active unless it
  // was closed (then its nearest surviving neighbour, right first, takes over).
  const removeTabs = useCallback((closing: ReadonlySet<string>, isClosing: (wf: OpenWorkflow, index: number) => boolean) => {
    for (const closingId of closing) {
      cloudClosedDraftIds.current.add(closingId);
      cloudCreateFailed.current.delete(closingId);
      const timer = cloudSaveTimers.current.get(closingId);
      if (timer) clearTimeout(timer);
      cloudSaveTimers.current.delete(closingId);
      cloudScheduledKeys.current.delete(closingId);
      cloudLatestKeys.current.delete(closingId);
    }
    writeCloudDrafts(cloudDraftKey, readCloudDrafts(cloudDraftKey).filter(wf => !closing.has(wf.id)));
    setCloudSaveStates(prev => {
      if (!Object.keys(prev).some(id => closing.has(id))) return prev;
      const next = { ...prev };
      for (const id of closing) delete next[id];
      return next;
    });
    // Both updaters run in this order (workflows is declared first), so the
    // index updater sees the exact lists this removal produced. newIndex maps
    // each old position to its position after the removal, or -1.
    let newIndex: number[] = [];
    setWorkflows(prev => {
      const next: OpenWorkflow[] = [];
      newIndex = prev.map((wf, index) => (isClosing(wf, index) ? -1 : next.push(wf) - 1));
      // An empty editor is a local blank draft until New creates a server row.
      if (next.length === 0) next.push(emptyWorkflow());
      return next;
    });
    setActiveIndex(prev => {
      if ((newIndex[prev] ?? -1) >= 0) return newIndex[prev];
      for (let i = prev + 1; i < newIndex.length; i += 1) {
        if (newIndex[i] >= 0) return newIndex[i];
      }
      for (let i = Math.min(prev, newIndex.length) - 1; i >= 0; i -= 1) {
        if (newIndex[i] >= 0) return newIndex[i];
      }
      return 0;
    });
  }, [cloudDraftKey, setActiveIndex]);

  const closeTabs = useCallback((ids: readonly string[]) => {
    const closing = new Set(ids.filter(Boolean));
    if (closing.size === 0) return;
    removeTabs(closing, wf => closing.has(wf.id));
  }, [removeTabs]);

  const closeTab = useCallback((index: number) => {
    const closingId = workflows[index]?.id;
    if (closingId) removeTabs(new Set([closingId]), (_, position) => position === index);
  }, [workflows, removeTabs]);

  const reorderWorkflows = useCallback((from: number, to: number) => {
    setWorkflows(prev => {
      const next = [...prev];
      const [removed] = next.splice(from, 1);
      next.splice(to, 0, removed);
      return next;
    });
    setActiveIndex(prev => {
      if (prev === from) return to;
      if (from < to && prev > from && prev <= to) return prev - 1;
      if (from > to && prev < from && prev >= to) return prev + 1;
      return prev;
    });
  }, [setActiveIndex]);

  // A failed validation request says nothing about the workflow: keep the last
  // known result instead of reporting it valid, and let only the newest of
  // overlapping requests (auto-validate plus Run) update the indicator.
  const validate = useCallback(async (wf: Workflow) => {
    const requestId = ++validateRequestIdRef.current;
    try {
      const data = await apiPost<{ valid: boolean; errors: string[] }>('/workflow/validate', { workflow: wf });
      if (editorMode && !isCurrentCloudGeneration(cloudGeneration, cloudDraftKey)) {
        return { valid: false, errors: ['The account or team changed. Validate this workflow again.'] };
      }
      if (requestId === validateRequestIdRef.current) setValidation(data);
      return data;
    } catch (error) {
      if (editorMode && !isCurrentCloudGeneration(cloudGeneration, cloudDraftKey)) {
        return { valid: false, errors: ['The account or team changed. Validate this workflow again.'] };
      }
      if (getMcpRuntime()) {
        const failed = { valid: false, errors: [error instanceof Error ? error.message : 'Cloud validation failed.'] };
        if (requestId === validateRequestIdRef.current) setValidation(failed);
        return failed;
      }
      logError('workflow.validate', error);
      return null;
    }
  }, [editorMode, cloudGeneration, cloudDraftKey, isCurrentCloudGeneration]);

  const resolve = useCallback(async (wf: Workflow) => {
    const requestId = ++resolveRequestIdRef.current;
    try {
      const data = await apiPost<ResolveReport>('/manager/resolve', { workflow: wf });
      if (editorMode && !isCurrentCloudGeneration(cloudGeneration, cloudDraftKey)) return null;
      if (requestId === resolveRequestIdRef.current) {
        setResolveReport(data);
      }
      return data;
    } catch (err) {
      if (editorMode && !isCurrentCloudGeneration(cloudGeneration, cloudDraftKey)) return null;
      logError('workflow.resolve', err);
    }
    if (requestId === resolveRequestIdRef.current) {
      setResolveReport(null);
    }
    return null;
  }, [editorMode, cloudGeneration, cloudDraftKey, isCurrentCloudGeneration]);

  const submitRun = useCallback(async (wf: Workflow, options?: {
    no_cache?: boolean;
    name?: string;
    environment?: string;
    force_nodes?: string[];
    target_nodes?: string[];
    parameters?: Record<string, unknown>;
    dry_run?: boolean;
    resume_checkpoint?: Record<string, unknown>;
    /** Cloud compute selection (preset or custom CPU/RAM) for the Batch run. */
    compute?: { resourceProfile?: string; compute?: { vcpu: number; ramGb: number } };
    /** Local "Run on Cloud": take the cloud submit path even when not in editor
     *  mode (persist to the team DB + submit to Batch instead of the local host). */
    forceCloud?: boolean;
    /** Cloud run inputs (e.g. uploaded-file key map from the pre-flight). */
    inputs?: CloudRunInputs;
  }) => {
    const ensureOwner = () => {
      if (editorMode && !isCurrentCloudGeneration(cloudGeneration, cloudDraftKey)) {
        throw new Error('The account or team changed. Run this workflow again from its original account.');
      }
    };
    ensureOwner();
    if ((editorMode || options?.forceCloud) && options?.dry_run) {
      throw new Error('Dry-run execution previews are available in the desktop app. Use cloud validation before submitting a cloud run.');
    }
    // Cloud editor OR local "Run on Cloud": persist the current definition, then
    // submit to the cloud Batch runner. Dry-run previews still use the local
    // editing backend.
    if ((editorMode || options?.forceCloud) && !options?.dry_run) {
      const unsupportedOptions = [
        options?.target_nodes?.length ? 'target_nodes' : null,
        options?.force_nodes?.length ? 'force_nodes' : null,
        options?.resume_checkpoint !== undefined ? 'resume_checkpoint' : null,
        options?.environment ? 'environment' : null,
        options?.no_cache === true ? 'no_cache' : null,
      ].filter((option): option is string => option !== null);
      if (unsupportedOptions.length > 0) {
        throw new Error(
          `Cloud runs do not yet support these execution options: ${unsupportedOptions.join(', ')}`,
        );
      }
      const stagedPaths = new Set(Object.keys(options?.inputs?.artifacts ?? {}));
      const unstagedPaths = collectLocalInputArtifacts(wf, options?.parameters ?? {}, {}, { includeCloudUploads: true })
        .filter(artifact => !isCuratedTemplateInputArtifact(artifact))
        .map(artifact => artifact.path)
        .filter(path => !stagedPaths.has(path));
      if (unstagedPaths.length > 0) {
        throw new Error(
          `Cloud run has unstaged local input paths: ${unstagedPaths.join(', ')}`,
        );
      }
      // Persist the latest definition, then submit to the cloud Batch runner.
      const writeContext = cloudWriteContextRef.current;
      if (editorMode && !writeContext) throw new Error('Cloud write identity unavailable');
      let id: string;
      try {
        if (options?.forceCloud && !editorMode) {
          // A local workflow id is generated client-side and does not identify
          // a DB row, so the desktop remembers which cloud row it created.
          id = await persistRunOnCloudTarget(wf, writeContext, runTargetsKey);
        } else {
          id = wf.id || (await (writeContext
            ? createCloudWorkflow(wf.name || i18n.t('common.untitled'), writeContext)
            : createCloudWorkflow(wf.name || i18n.t('common.untitled')))).id as string;
          ensureOwner();
          const persisted = { ...wf, id };
          await (writeContext ? saveCloudWorkflow(persisted, writeContext) : saveCloudWorkflow(persisted));
        }
      } catch (err) {
        logError('cloud.run.save', err);
        throw err;
      }
      ensureOwner();
      const res = await submitCloudRun(
        id,
        options?.compute,
        options?.inputs,
        options?.parameters,
      );
      ensureOwner();
      return {
        run_id: res.runId,
        status: 'submitted',
        cloud: true,
        dashboard_url: res.dashboardUrl,
        name: options?.name,
        workflow_name: wf.name,
      } as unknown as RunRecord;
    }
    const r = await apiRequest('/runs', {
      method: 'POST',
      json: {
        workflow: wf,
        workflow_id: wf.id || null,
        name: options?.name || wf.name || i18n.t('common.untitled'),
        no_cache: options?.no_cache || false,
        environment: options?.environment || null,
        force_nodes: options?.force_nodes || [],
        target_nodes: options?.target_nodes || [],
        parameters: options?.parameters || {},
        ...(options?.dry_run !== undefined ? { dry_run: options.dry_run } : {}),
        ...(options?.resume_checkpoint !== undefined ? { resume_checkpoint: options.resume_checkpoint } : {}),
      },
    });
    const data = await r.json();
    return data as RunRecord;
  }, [editorMode, cloudGeneration, cloudDraftKey, isCurrentCloudGeneration, runTargetsKey]);

  return {
    workflows: editorMode && cloudScopeChanging ? [hiddenWorkflow.current] : workflows,
    activeIndex: editorMode && cloudScopeChanging ? 0 : activeIndex,
    activeWorkflow: editorMode && cloudScopeChanging ? hiddenWorkflow.current : activeWorkflow,
    validation: editorMode && cloudScopeChanging ? { valid: true, errors: [] } : validation,
    setWorkflow, updateWorkflow, addTab, addWorkflow, addCloudWorkflow, closeTab, closeTabs, reorderWorkflows, setActiveIndex,
    openCloudWorkflow, newCloudWorkflow,
    cloudSaveStates: editorMode && cloudScopeChanging ? {} : cloudSaveStates, retryCloudSave,
    validate, resolve, resolveReport: editorMode && cloudScopeChanging ? null : resolveReport, clearResolveReport, submitRun,
    addRun, updateRun, setRuns,
    cloudRestored: !cloudScopeChanging && cloudRestored,
    cloudLoadError: !cloudScopeChanging && cloudLoadError,
  };
}
