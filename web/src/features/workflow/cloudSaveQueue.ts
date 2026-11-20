// Saving the hosted editor's tabs to their cloud rows. One queue serves one
// account and team; a change of either retires it, and nothing it still has in
// flight can touch the tabs or the rows of whoever comes next.
//
// Each tab is debounced on its own and its writes reach the server in edit
// order. A draft gets its row once, under a creation key stored before the
// request, so a lost response or a reload resolves to the same row. Every save
// names the revision of the row it was made from, so two editors of one row
// cannot overwrite each other unseen.

import {
  cloudWorkflowRevision,
  createCloudWorkflow,
  getCloudWorkflow,
  saveCloudWorkflow,
  WebsiteApiError,
  type CloudWriteContext,
} from '../../api/website';
import i18n from '../../i18n';
import { logError } from '../../state/logging';
import type { Workflow } from '../../types';
import type { DocumentBaseline, SaveStatus, WorkflowDocuments } from './documents';
import { createRequestId, isSubstantiveDraft, normalizeWorkflow, workflowSaveKey, type OpenWorkflow } from './openWorkflow';

/** A tab whose content is not confirmed saved: waiting, on its way, refused, or still getting its row. */
export type CloudSaveState = { key: string; phase: 'pending' | 'saving' | 'error' | 'creating'; conflict?: boolean };
export type CloudSaveStates = Readonly<Record<string, CloudSaveState>>;

const CLOUD_DRAFTS_KEY = 'bionodulo.cloud.drafts';
const SAVE_DELAY_MS = 1200;

export function cloudScopeId(userId?: string, teamId?: string): string | null {
  if (!userId || !teamId) return null;
  const encode = (id: string) => encodeURIComponent(id).replace(/\./g, '%2E');
  return `${encode(userId)}.${encode(teamId)}`;
}

/** Where one account and team's drafts without a row are kept in this browser. */
export function cloudDraftsKey(scope: string | null): string | null {
  return scope ? `${CLOUD_DRAFTS_KEY}.${scope}` : null;
}

export function readCloudDrafts(storageKey: string | null): OpenWorkflow[] {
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

export function writeCloudDrafts(storageKey: string | null, drafts: Workflow[]): boolean {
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

function sameInstant(a: string | undefined, b: string | undefined): boolean {
  return Boolean(a && b) && Date.parse(a!) === Date.parse(b!);
}

function statusOf(state: CloudSaveState | undefined): SaveStatus {
  if (!state) return 'saved';
  if (state.phase !== 'error') return 'saving';
  return state.conflict ? 'conflict' : 'error';
}

/** What the queue asks of the editor whose tabs it saves. */
export interface CloudSaveHost {
  /** Holds each tab's saved state and row revision. */
  documents: WorkflowDocuments;
  /** False once that editor is gone. */
  isMounted(): boolean;
  /** Gives an open draft the key its creation request is sent under. */
  setRequestId(draftId: string, requestId: string): void;
  /** The draft's row exists: its tab goes on under the row's id. `closed` when the user closed the draft meanwhile. */
  onCreated(draftId: string, rowId: string, closed: boolean): void;
}

/** What a queue leaves behind for the next queue of the same account and team. */
export interface ParkedQueue {
  serverIds: Set<string>;
  baselines: Map<string, DocumentBaseline>;
  states: CloudSaveStates;
  createdIds: Map<string, string>;
  closedDraftIds: Set<string>;
}

export class CloudSaveQueue {
  private retired = false;
  private readonly serverIds = new Set<string>();
  private readonly timers = new Map<string, ReturnType<typeof setTimeout>>();
  private readonly scheduledKeys = new Map<string, string>();
  private readonly queuedKeys = new Map<string, string>();
  private readonly chains = new Map<string, Promise<void>>();
  private readonly latestKeys = new Map<string, string>();
  private readonly createRequests = new Map<string, Promise<void>>();
  private readonly createFailed = new Set<string>();
  private readonly createdIds = new Map<string, string>();
  private readonly closedDraftIds = new Set<string>();
  private states: CloudSaveStates = {};
  private readonly listeners = new Set<() => void>();

  constructor(
    /** Identifies the account and team; null in a local editor and while the account is not known. */
    readonly scope: string | null,
    /** The account and team every write names, so the website refuses it after a change of sign-in. */
    readonly writeContext: CloudWriteContext | null,
    private readonly host: CloudSaveHost,
  ) {}

  get draftKey(): string | null {
    return cloudDraftsKey(this.scope);
  }

  private get documents(): WorkflowDocuments {
    return this.host.documents;
  }

  /** False once the account or team changed or the editor is gone: nothing may be written or shown for this queue any more. */
  alive(): boolean {
    return !this.retired && this.host.isMounted();
  }

  /** Stops accepting work at once; timers are cleared by dispose. */
  retire(): void {
    this.retired = true;
  }

  dispose(): void {
    this.retired = true;
    for (const timer of this.timers.values()) clearTimeout(timer);
    this.timers.clear();
  }

  // --- Save states ---------------------------------------------------------

  getStates = (): CloudSaveStates => this.states;

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => { this.listeners.delete(listener); };
  };

  private setStates(update: (previous: CloudSaveStates) => CloudSaveStates): void {
    const previous = this.states;
    const next = update(previous);
    if (next === previous) return;
    this.states = next;
    for (const id of new Set([...Object.keys(previous), ...Object.keys(next)])) {
      if (previous[id] !== next[id]) this.documents.setSaveStatus(id, statusOf(next[id]));
    }
    for (const listener of this.listeners) listener();
  }

  private setState(id: string, state: CloudSaveState): void {
    this.setStates(previous => {
      const current = previous[id];
      return current && current.key === state.key && current.phase === state.phase && current.conflict === state.conflict
        ? previous : { ...previous, [id]: state };
    });
  }

  private clearStates(ids: Iterable<string>): void {
    this.setStates(previous => {
      const gone = [...ids].filter(id => previous[id]);
      if (gone.length === 0) return previous;
      const next = { ...previous };
      for (const id of gone) delete next[id];
      return next;
    });
  }

  private failed(id: string, key: string): CloudSaveState {
    return this.documents.isConflicted(id) ? { key, phase: 'error', conflict: true } : { key, phase: 'error' };
  }

  private clearTimer(id: string): void {
    const timer = this.timers.get(id);
    if (timer) clearTimeout(timer);
    this.timers.delete(id);
    this.scheduledKeys.delete(id);
  }

  // --- Rows ----------------------------------------------------------------

  isServerBacked(id: string): boolean {
    return this.serverIds.has(id);
  }

  /** A row this session read or was handed: the content it came with is its saved state. */
  trackServerRow(wf: OpenWorkflow, revision?: string): void {
    this.serverIds.add(wf.id);
    this.documents.markSaved(wf.id, workflowSaveKey(wf), revision);
  }

  /** Unsaved against the row, or with a save still on its way. */
  isDirty(wf: OpenWorkflow): boolean {
    return this.documents.savedKey(wf.id) !== workflowSaveKey(wf) || this.queuedKeys.has(wf.id);
  }

  // --- Parking -------------------------------------------------------------

  /** Stops the queue and hands back what a later queue of the same account and team carries on from. */
  park(): ParkedQueue {
    const baselines = new Map<string, DocumentBaseline>();
    for (const id of this.serverIds) {
      const baseline = this.documents.baseline(id);
      if (baseline) baselines.set(id, baseline);
    }
    this.dispose();
    return {
      serverIds: new Set(this.serverIds), baselines, states: this.states,
      createdIds: new Map(this.createdIds), closedDraftIds: new Set(this.closedDraftIds),
    };
  }

  /**
   * Takes up the tabs this account and team had open: `parked` is what their
   * last queue left, if they were here before. What was unsaved then is not
   * sent by itself; it waits for an explicit retry.
   */
  restore(parked: ParkedQueue | undefined, workflows: readonly OpenWorkflow[]): void {
    for (const id of parked?.serverIds ?? []) this.serverIds.add(id);
    for (const [id, baseline] of parked?.baselines ?? []) this.documents.restoreBaseline(id, baseline);
    for (const [draftId, rowId] of parked?.createdIds ?? []) this.createdIds.set(draftId, rowId);
    for (const id of parked?.closedDraftIds ?? []) this.closedDraftIds.add(id);
    const states: Record<string, CloudSaveState> = { ...parked?.states };
    for (const wf of workflows) {
      const key = workflowSaveKey(wf);
      const serverBacked = this.serverIds.has(wf.id);
      if (serverBacked ? this.documents.savedKey(wf.id) !== key : isSubstantiveDraft(wf)) {
        states[wf.id] = this.failed(wf.id, key);
        if (!serverBacked && parked) this.createFailed.add(wf.id);
      }
    }
    this.setStates(() => states);
  }

  // --- Saving --------------------------------------------------------------

  /**
   * Looks at every open tab after a change: drafts get their row, edited rows
   * get a debounced save, and a tab back at its saved content has nothing
   * pending. `restored` is false until the tabs that were open last time are
   * known; drafts wait for that.
   */
  sync(workflows: readonly OpenWorkflow[], restored: boolean): void {
    if (!this.alive()) return;
    const open = new Set(workflows.map(wf => wf.id));
    this.clearStates(Object.keys(this.states).filter(id => !open.has(id)));
    for (const wf of workflows) {
      const id = wf.id;
      const key = workflowSaveKey(wf);
      if (!this.serverIds.has(id)) {
        if (restored && isSubstantiveDraft(wf)) {
          if (!this.createFailed.has(id)) void this.create(wf);
          else if (this.states[id]?.phase !== 'error') this.setState(id, { key, phase: 'error' });
        }
        continue;
      }
      // cloudPending = row still being created server-side; its temp id would 404.
      if (wf.cloudPending) continue;
      this.latestKeys.set(id, key);
      // Switching tabs must not cancel another tab's pending save; only a
      // change of this tab's own content replaces its timer.
      if (this.scheduledKeys.get(id) !== key) this.clearTimer(id);
      const saved = this.documents.savedKey(id) === key && !this.queuedKeys.has(id);
      if (saved || this.scheduledKeys.get(id) === key || this.queuedKeys.get(id) === key) {
        if (!this.queuedKeys.has(id) && this.scheduledKeys.get(id) !== key && this.states[id] && this.states[id].key !== key) {
          this.clearStates([id]);
        }
        continue;
      }
      // Failed saves wait for an explicit retry; unrelated renders must not
      // silently clear the error or start an unbounded retry loop.
      if (this.states[id]?.key === key && this.states[id].phase === 'error') continue;
      // A newer revision of the row exists: nothing is sent until it is loaded.
      if (this.documents.isConflicted(id)) {
        this.setState(id, this.failed(id, key));
        continue;
      }
      this.schedule(wf);
    }
  }

  /** Saves the tab once its edits pause, or at once. */
  schedule(wf: OpenWorkflow, immediate = false): void {
    if (!this.alive() || wf.cloudPending) return;
    const id = wf.id;
    const key = workflowSaveKey(wf);
    this.latestKeys.set(id, key);
    this.clearTimer(id);
    this.setState(id, { key, phase: 'pending' });
    this.scheduledKeys.set(id, key);
    this.timers.set(id, setTimeout(() => {
      this.timers.delete(id);
      this.scheduledKeys.delete(id);
      void this.enqueue(wf, key).catch(() => undefined);
    }, immediate ? 0 : SAVE_DELAY_MS));
  }

  /**
   * Saves this content ahead of the debounce and reports the outcome, behind
   * any save of the tab already on its way. A run must not start from a row
   * that does not hold what is on screen.
   */
  saveNow(wf: OpenWorkflow): Promise<void> {
    if (!this.alive()) return Promise.resolve();
    const id = wf.id;
    if (!this.serverIds.has(id)) {
      if (!this.writeContext) return Promise.reject(new Error('Cloud write identity unavailable'));
      return saveCloudWorkflow(wf, this.writeContext).then(() => undefined);
    }
    const key = workflowSaveKey(wf);
    this.latestKeys.set(id, key);
    this.clearTimer(id);
    this.setState(id, { key, phase: 'pending' });
    return this.enqueue(wf, key);
  }

  /** The user asked again for a save that failed. */
  retry(wf: OpenWorkflow): void {
    if (this.serverIds.has(wf.id)) this.schedule(wf, true);
    else void this.create(wf, true);
  }

  // Writes of one tab finish in edit order even if a slower request overlaps
  // the next debounce. The returned promise rejects when this write failed;
  // the chain itself never does.
  private enqueue(wf: OpenWorkflow, key: string): Promise<void> {
    const id = wf.id;
    this.queuedKeys.set(id, key);
    const outcome = (this.chains.get(id) ?? Promise.resolve()).then(() => this.put(wf, key));
    this.chains.set(id, outcome.catch(() => undefined));
    return outcome;
  }

  private async put(wf: OpenWorkflow, key: string): Promise<void> {
    const id = wf.id;
    if (!this.alive()) return;
    if (this.latestKeys.get(id) === key && this.states[id]?.key === key) this.setState(id, { key, phase: 'saving' });
    // In a live shared session every participant saves the same merged
    // content, so a revision check would only set them against each other.
    const expected = this.documents.isShared(id) ? undefined : this.documents.updatedAt(id);
    try {
      if (!this.writeContext) throw new Error('Cloud write identity unavailable');
      if (this.documents.isConflicted(id)) throw new Error(i18n.t('cloudSave.conflictMessage'));
      const row = await saveCloudWorkflow(wf, expected === undefined
        ? this.writeContext : { ...this.writeContext, expectedUpdatedAt: expected });
      if (!this.alive()) return;
      // The saved content is the baseline from here on, so an Undo to an
      // older state is unsaved again.
      this.documents.markSaved(id, key, this.documents.isShared(id) ? undefined : row?.updatedAt);
      if (this.latestKeys.get(id) === key && this.states[id]?.key === key) this.clearStates([id]);
    } catch (error) {
      if (!this.alive()) return;
      logError('cloud.workflows.save', error);
      if (expected !== undefined && error instanceof WebsiteApiError && error.status === 409
        && await this.rowChangedSince(id, expected)
        && this.alive() && this.documents.updatedAt(id) === expected && !this.documents.isShared(id)) {
        this.documents.setConflicted(id);
      }
      if (!this.alive()) return;
      if (this.latestKeys.get(id) === key && this.states[id]?.key === key) this.setState(id, this.failed(id, key));
      throw error;
    } finally {
      if (this.alive() && this.queuedKeys.get(id) === key) this.queuedKeys.delete(id);
    }
  }

  // The website answers 409 both to a stale revision and to a changed sign-in.
  // Only a row that really moved on is a conflict, so the row is read again.
  private async rowChangedSince(id: string, revision: string): Promise<boolean> {
    try {
      return !sameInstant(cloudWorkflowRevision(await getCloudWorkflow(id)), revision);
    } catch {
      return false;
    }
  }

  /** The row's newer content replaces the tab's: it is the saved state now, and nothing of the older content is sent. */
  adopt(remote: OpenWorkflow, revision?: string): void {
    const id = remote.id;
    this.clearTimer(id);
    this.latestKeys.set(id, workflowSaveKey(remote));
    this.documents.markSaved(id, workflowSaveKey(remote), revision);
    this.clearStates([id]);
  }

  /** A newer revision of the row exists while this tab has unsaved changes: they are kept, and no longer sent. */
  markConflict(wf: OpenWorkflow): void {
    this.clearTimer(wf.id);
    this.documents.setConflicted(wf.id);
    this.setState(wf.id, this.failed(wf.id, workflowSaveKey(wf)));
  }

  // --- Drafts --------------------------------------------------------------

  /**
   * Creates the draft's row, once. A failed creation waits for a retry, which
   * replays the same request key.
   */
  create(wf: OpenWorkflow, retry = false): Promise<void> | undefined {
    const draftId = wf.id;
    if (!this.alive() || this.serverIds.has(draftId) || this.createdIds.has(draftId)) return undefined;
    const inFlight = this.createRequests.get(draftId);
    if (inFlight) return inFlight;
    if (this.createFailed.has(draftId) && !retry) return undefined;
    this.createFailed.delete(draftId);
    const draft = { ...wf, cloudRequestId: wf.cloudRequestId || createRequestId() };
    const key = workflowSaveKey(draft);
    // Persist the key and document before POST. If its response is lost or the
    // page reloads, replaying this key resolves the same server row.
    const stored = readCloudDrafts(this.draftKey).filter(item => item.id !== draftId);
    if (!writeCloudDrafts(this.draftKey, [...stored, draft])) {
      this.createFailed.add(draftId);
      this.setState(draftId, { key, phase: 'error' });
      return undefined;
    }
    if (!wf.cloudRequestId) this.host.setRequestId(draftId, draft.cloudRequestId);
    this.setState(draftId, { key, phase: 'creating' });
    const request = createCloudWorkflow(draft.name || i18n.t('common.untitled'), {
      clientRequestId: draft.cloudRequestId, workflow: draft, ...this.writeContext,
    }).then(created => {
      if (!this.alive()) return;
      const rowId = created.id;
      if (!rowId) throw new Error('Cloud workflow has no ID');
      this.createdIds.set(draftId, rowId);
      this.serverIds.add(rowId);
      // The tab keeps its undo steps under the row's id; what the row holds is
      // its saved state, so edits made meanwhile are saved next.
      this.documents.rename(draftId, rowId);
      this.documents.markSaved(rowId, workflowSaveKey(created), cloudWorkflowRevision(created));
      this.host.onCreated(draftId, rowId, this.closedDraftIds.has(draftId));
      this.clearStates([draftId]);
    }).catch(err => {
      if (!this.alive()) return;
      this.createFailed.add(draftId);
      logError('cloud.workflows.createDraft', err);
      this.setState(draftId, { key, phase: 'error' });
    }).finally(() => {
      if (this.alive() && this.createRequests.get(draftId) === request) this.createRequests.delete(draftId);
    });
    this.createRequests.set(draftId, request);
    return request;
  }

  /** The tabs were closed: nothing more is saved for them, and their drafts are forgotten. */
  close(ids: ReadonlySet<string>): void {
    for (const id of ids) {
      this.closedDraftIds.add(id);
      this.createFailed.delete(id);
      this.clearTimer(id);
      this.latestKeys.delete(id);
    }
    writeCloudDrafts(this.draftKey, readCloudDrafts(this.draftKey).filter(wf => !ids.has(wf.id)));
    this.clearStates(ids);
  }
}
