// Saving the hosted editor's tabs to their cloud rows. One queue serves one
// account and team; a change of either retires it, and nothing it still has in
// flight can touch the tabs or the rows of whoever comes next.
//
// Each tab is debounced on its own and its writes reach the server in edit
// order. A draft gets its row once, under a creation key stored before the
// request, so a lost response or a reload resolves to the same row. Every save
// names the revision of the row it was made from, so two editors of one row
// cannot overwrite each other unseen.
//
// A tab with a row is in one of these states:
//   clean      the row holds the tab's content; it has no save state
//   scheduled  edited; a timer will send it ('pending')
//   in flight  a request is out ('saving'); a newer edit waits behind it as
//              'pending' and is sent with the revision the first one returns
//   failed     the last request failed ('error'): nothing is sent until the
//              user retries or edits again
//   conflict   the row holds someone else's newer content ('error' with
//              conflict): nothing is sent until the tab loads that revision
//              (adopt), and until then the tab counts as unsaved
//   parked     the account or team changed: nothing is sent, and what was
//              unsaved comes back as failed when they return
//   retired    the queue of an account that left: its answers change nothing
// A refused save is a conflict only when the row holds content that is neither
// what this tab saved or sent itself nor a save from the tab's live room.

import {
  cloudWorkflowRevision,
  createCloudWorkflow,
  getCloudWorkflow,
  rowToWorkflow,
  saveCloudWorkflow,
  WebsiteApiError,
  workflowDefinition,
  type CloudWriteContext,
  type WorkflowRow,
} from '../../api/website';
import i18n from '../../i18n';
import { getMcpRuntime } from '../../mcp/runtime';
import { logError } from '../../state/logging';
import type { Workflow } from '../../types';
import type { DocumentBaseline, SaveStatus, WorkflowDocuments } from './documents';
import { createRequestId, isSubstantiveDraft, normalizeWorkflow, workflowSaveKey, type OpenWorkflow } from './openWorkflow';

/** A tab whose content is not confirmed saved: waiting, on its way, refused, or still getting its row. */
export type CloudSaveState = { key: string; phase: 'pending' | 'saving' | 'error' | 'creating'; conflict?: boolean };
export type CloudSaveStates = Readonly<Record<string, CloudSaveState>>;

const CLOUD_DRAFTS_KEY = 'bionodulo.cloud.drafts';
const SAVE_DELAY_MS = 1200;
// How often one save is sent again after its row turned out to have moved
// without a conflict. In a live room every participant saves each change.
const MAX_RESENDS = 3;

/**
 * Where work is kept while no account is known (signed out, or the account
 * could not be read). The scope of an account always contains a dot, so the
 * two cannot collide.
 */
export const SIGNED_OUT_SCOPE = 'signed-out';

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

export function clearCloudDrafts(storageKey: string | null): void {
  if (!storageKey) return;
  lastDraftWrites.delete(storageKey);
  try {
    localStorage.removeItem(storageKey);
  } catch (err) {
    logError('cloud.workflows.drafts', err);
  }
}

function sameInstant(a: string | undefined, b: string | undefined): boolean {
  return Boolean(a && b) && Date.parse(a!) === Date.parse(b!);
}

function stableJson(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(item => stableJson(item)).join(',')}]`;
  if (value && typeof value === 'object') {
    const fields = value as Record<string, unknown>;
    return `{${Object.keys(fields).filter(name => fields[name] !== undefined).sort()
      .map(name => `${JSON.stringify(name)}:${stableJson(fields[name])}`).join(',')}}`;
  }
  return JSON.stringify(value) ?? 'null';
}

// Two independent 32-bit hashes and the length: enough to tell content apart,
// not a defence against someone constructing a collision.
function digest(text: string): string {
  let a = 0xdeadbeef;
  let b = 0x41c6ce57;
  for (let index = 0; index < text.length; index += 1) {
    const code = text.charCodeAt(index);
    a = Math.imul(a ^ code, 2654435761);
    b = Math.imul(b ^ code, 1597334677);
  }
  a = Math.imul(a ^ (a >>> 16), 2246822507) ^ Math.imul(b ^ (b >>> 13), 3266489909);
  b = Math.imul(b ^ (b >>> 16), 2246822507) ^ Math.imul(a ^ (a >>> 13), 3266489909);
  return `${text.length.toString(36)}.${(b >>> 0).toString(36)}.${(a >>> 0).toString(36)}`;
}

/**
 * Identifies what a row holds once it has stored the content with this save
 * key, and what a row that was read back holds. The website trims the name and
 * the description and its store reorders the keys of the definition, so the
 * save key of a row read back is not the key of the workflow that was sent.
 * It is short, so a tab can remember every write whose outcome it does not
 * know.
 */
export function storedContentId(saveKey: string): string {
  const sent = JSON.parse(saveKey) as { name: string; description: string | null; definition: WorkflowRow['definition'] };
  const stored = rowToWorkflow({
    id: '', name: sent.name.trim(), description: sent.description?.trim() || null, definition: sent.definition,
  });
  return digest(stableJson([stored.name, stored.description || null, workflowDefinition(stored)]));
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
  /** Per row, the content of the writes whose outcome was not known when the queue stopped. */
  sent: Map<string, Set<string>>;
}

export class CloudSaveQueue {
  private retired = false;
  private readonly serverIds = new Set<string>();
  private readonly timers = new Map<string, ReturnType<typeof setTimeout>>();
  private readonly scheduledKeys = new Map<string, string>();
  private readonly queuedKeys = new Map<string, string>();
  private readonly chains = new Map<string, Promise<void>>();
  private readonly latestKeys = new Map<string, string>();
  // Per row, the content of every write sent since its revision was last
  // confirmed. A write can be stored and its answer lost, so a refusal of the
  // next one may be about this tab's own earlier write.
  private readonly sent = new Map<string, Set<string>>();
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

  /** The revision a run of this row names, so the run is refused once the row holds something else. */
  revision(id: string): string | undefined {
    return this.documents.updatedAt(id);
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
      sent: new Map([...this.sent].map(([id, contents]) => [id, new Set(contents)])),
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
    for (const [id, contents] of parked?.sent ?? []) this.sent.set(id, new Set(contents));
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
      // A newer revision of the row exists: nothing is sent until the tab has
      // loaded it, and until then the tab is unsaved whatever it holds.
      if (this.documents.isConflicted(id)) {
        this.clearTimer(id);
        this.setState(id, this.failed(id, key));
        continue;
      }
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
   * that does not hold what is on screen. A row that already holds it is not
   * written again: every write moves the row's revision, which everyone else
   * who has the workflow open would then have to catch up with.
   */
  saveNow(wf: OpenWorkflow): Promise<void> {
    if (!this.alive()) return Promise.resolve();
    const id = wf.id;
    if (!this.serverIds.has(id)) {
      if (!this.writeContext) return Promise.reject(new Error('Cloud write identity unavailable'));
      return saveCloudWorkflow(wf, this.writeContext).then(() => undefined);
    }
    const key = workflowSaveKey(wf);
    if (this.documents.savedKey(id) === key && !this.queuedKeys.has(id) && !this.documents.isConflicted(id)) {
      return Promise.resolve();
    }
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
    try {
      // An earlier write of the same content was confirmed while this one waited.
      if (this.documents.savedKey(id) === key && !this.documents.isConflicted(id)) {
        if (this.latestKeys.get(id) === key) this.clearStates([id]);
        return;
      }
      if (this.latestKeys.get(id) === key && this.states[id]?.key === key) this.setState(id, { key, phase: 'saving' });
      for (let resends = 0; ; resends += 1) {
        const expected = this.documents.updatedAt(id);
        try {
          if (!this.writeContext) throw new Error('Cloud write identity unavailable');
          if (this.documents.isConflicted(id)) throw new Error(i18n.t('cloudSave.conflictMessage'));
          this.noteSent(id, key);
          const row = await saveCloudWorkflow(wf, expected === undefined
            ? this.writeContext : { ...this.writeContext, expectedUpdatedAt: expected });
          if (!this.alive()) return;
          this.confirm(id, key, row?.updatedAt);
          return;
        } catch (error) {
          if (!this.alive()) return;
          logError('cloud.workflows.save', error);
          const refused = expected !== undefined && error instanceof WebsiteApiError && error.status === 409;
          const outcome = refused ? await this.settleRefusal(id, key, expected, resends < MAX_RESENDS) : 'failed';
          if (!this.alive()) return;
          if (outcome === 'stored') return;
          if (outcome === 'resend') continue;
          // The state follows the newest content, which may have gone back to
          // this write's while a later edit was pending.
          if (this.latestKeys.get(id) === key) this.setState(id, this.failed(id, key));
          throw error;
        }
      }
    } finally {
      if (this.alive() && this.queuedKeys.get(id) === key) this.queuedKeys.delete(id);
    }
  }

  private noteSent(id: string, key: string): void {
    const contents = this.sent.get(id) ?? new Set<string>();
    contents.add(storedContentId(key));
    this.sent.set(id, contents);
  }

  /** The row holds the content with this key at this revision: the saved state from here on, so an Undo to an older state is unsaved again. */
  private confirm(id: string, key: string, revision: string | undefined): void {
    this.sent.delete(id);
    this.documents.markSaved(id, key, revision);
    if (!this.documents.isShared(id)) this.documents.settleRoom(id);
    // Whatever key the state holds: the content may have gone back to this
    // write's while a later edit was pending.
    if (this.latestKeys.get(id) === key) this.clearStates([id]);
  }

  /** The tab's saves name this revision from here on. Nothing it sent against an older one can still be stored. */
  private rebase(id: string, revision: string): void {
    this.sent.delete(id);
    this.documents.rebase(id, revision);
    // Inside an MCP host the bridge names the revision of every write itself.
    getMcpRuntime()?.acceptRevision(id, revision);
  }

  /**
   * The website refused a save because the row is not at the revision the
   * save named. The row is read again to see who moved it:
   * - nobody (the website also answers 409 to a changed sign-in): a failed save;
   * - this tab, with a write whose answer never arrived, or a write that left
   *   the content as this tab last saved it: the tab goes on from the row's
   *   revision;
   * - someone in the tab's live room, where everyone saves the same merged
   *   content: likewise, the last writer wins;
   * - anyone else: a conflict.
   */
  private async settleRefusal(id: string, key: string, expected: string, mayResend: boolean): Promise<'stored' | 'resend' | 'failed'> {
    let row: Workflow;
    try {
      row = await getCloudWorkflow(id);
    } catch {
      return 'failed';
    }
    if (!this.alive() || this.documents.updatedAt(id) !== expected) return 'failed';
    const revision = cloudWorkflowRevision(row);
    if (!revision || sameInstant(revision, expected)) return 'failed';
    const held = storedContentId(workflowSaveKey(row));
    if (held === storedContentId(key)) {
      getMcpRuntime()?.acceptRevision(id, revision);
      this.confirm(id, key, revision);
      return 'stored';
    }
    if (!this.isOwnContent(id, held) && !this.documents.isRoomFed(id)) {
      this.documents.setConflicted(id);
      return 'failed';
    }
    if (!mayResend) return 'failed';
    this.rebase(id, revision);
    return 'resend';
  }

  /** Whether a row holding this content holds what the tab last saved, or a write of the tab whose outcome is not known. */
  private isOwnContent(id: string, held: string): boolean {
    const savedKey = this.documents.savedKey(id);
    return Boolean(this.sent.get(id)?.has(held)) || (savedKey !== undefined && storedContentId(savedKey) === held);
  }

  /**
   * A newer revision of the row was seen while the tab holds unsaved changes.
   * The tab goes on from that revision if the row holds what the tab saved or
   * sent itself; anything else there is a conflict.
   */
  meetNewerRow(wf: OpenWorkflow, row: Workflow, revision: string): void {
    if (!this.documents.isConflicted(wf.id) && this.isOwnContent(wf.id, storedContentId(workflowSaveKey(row)))) {
      this.rebase(wf.id, revision);
      return;
    }
    this.markConflict(wf);
  }

  /**
   * A run was refused because the row is not at the revision the tab is based
   * on. Resolves to the row's revision if the row still holds this content, or
   * a save from the tab's live room, so the run can be submitted against it.
   * Resolves to null when the tab itself has saved something else since: the
   * refusal stands, and nothing is wrong with the tab. Otherwise the tab is in
   * conflict and the run is not started.
   */
  async revisionForRun(wf: OpenWorkflow): Promise<string | null> {
    const id = wf.id;
    const key = workflowSaveKey(wf);
    const row = await getCloudWorkflow(id);
    if (!this.alive() || this.documents.savedKey(id) !== key) return null;
    const revision = cloudWorkflowRevision(row);
    if (revision && !this.documents.isConflicted(id)
      && (storedContentId(workflowSaveKey(row)) === storedContentId(key) || this.documents.isRoomFed(id))) {
      this.rebase(id, revision);
      return revision;
    }
    this.markConflict(wf);
    throw new Error(i18n.t('cloudSave.runStaleMessage'));
  }

  /**
   * Names the tab that is in a live room with other people, or none. A tab
   * that leaves its room takes the revision the room left the row at, so its
   * next save is checked against that: a later change from outside the room
   * is a conflict, and the last save of someone who was in the room is not.
   */
  setShared(id: string | null): void {
    const previous = this.documents.shared();
    this.documents.setShared(id);
    if (previous && previous !== id && this.alive() && this.serverIds.has(previous)) void this.leaveRoom(previous);
  }

  // Behind the tab's writes, so none of them names a revision this read is about to replace.
  private leaveRoom(id: string): Promise<void> {
    const left = (this.chains.get(id) ?? Promise.resolve()).then(async () => {
      if (!this.alive() || this.documents.isShared(id) || !this.documents.isRoomFed(id)) return;
      const expected = this.documents.updatedAt(id);
      try {
        const revision = cloudWorkflowRevision(await getCloudWorkflow(id));
        if (!this.alive() || this.documents.isShared(id) || this.documents.updatedAt(id) !== expected) return;
        if (revision) this.rebase(id, revision);
        this.documents.settleRoom(id);
      } catch (error) {
        // The tab stays marked as fed by its room, so a refusal of its next
        // save is still settled as a save from that room.
        logError('cloud.workflows.revision', error);
      }
    });
    this.chains.set(id, left);
    return left;
  }

  /** The row's newer content replaces the tab's: it is the saved state now, and nothing of the older content is sent. */
  adopt(remote: OpenWorkflow, revision?: string): void {
    const id = remote.id;
    this.clearTimer(id);
    this.latestKeys.set(id, workflowSaveKey(remote));
    this.sent.delete(id);
    this.documents.markSaved(id, workflowSaveKey(remote), revision);
    if (!this.documents.isShared(id)) this.documents.settleRoom(id);
    this.clearStates([id]);
  }

  /** A newer revision of the row exists that this tab does not hold: what it holds is kept, and no longer sent. */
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

  /** Whether the user closed this tab while this queue served the editor. */
  wasClosed(id: string): boolean {
    return this.closedDraftIds.has(id);
  }

  /** The tabs were closed: nothing more is saved for them, and their drafts are forgotten. */
  close(ids: ReadonlySet<string>): void {
    for (const id of ids) {
      this.closedDraftIds.add(id);
      this.createFailed.delete(id);
      this.clearTimer(id);
      this.latestKeys.delete(id);
      this.sent.delete(id);
    }
    writeCloudDrafts(this.draftKey, readCloudDrafts(this.draftKey).filter(wf => !ids.has(wf.id)));
    this.clearStates(ids);
  }
}
