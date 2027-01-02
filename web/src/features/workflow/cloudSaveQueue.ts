// Saving the hosted editor's tabs to their cloud rows. One queue serves one
// account and team; while the editor is at another account or team (also in a
// render that is not committed yet), nothing it still has in flight can touch
// the tabs or the rows of whoever comes next.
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
//              (adopt) or was bound to a room that holds it (settleWithRoom),
//              and until then the tab counts as unsaved
//   gone       the row was deleted ('error' with gone): the tab is a draft
//              again, kept in this browser, and gets a new row when the user
//              asks for it
//   parked     the account or team changed: nothing is sent, and what was
//              unsaved comes back as failed when they return
//   retired    the editor is at another account or team, or the queue was
//              disposed: its answers change nothing
// A refused save is a conflict unless the row holds what this tab saved or
// sent itself, or a save of the tab's room. That a tab is in a room, or took
// content from one, does not make a row the room's save. Two things do
// (newest.ts): the room's stamp names the row's revision, so the room, and
// with it the tab, holds that save and what was done since; or the tab holds
// everything the row changed since the tab's last save, so nothing is lost
// whoever saved it. A row nobody can show to be the room's stays: the person
// whose save was refused is told and chooses.
//
// The saved state of a tab is always a pair that was true together: a content
// and the revision at which the row held it. A tab is never moved to a
// revision that holds something else without that content becoming its saved
// state, so a tab that counts as saved holds what a run of its revision
// executes. One case is kept apart (rowDiffers): a row that holds links the
// editor leaves out on opening. Its tab counts as saved, since the person
// changed nothing, but a run would execute the row, so the next save or run
// writes it although the tab was not edited.

import type { WorkflowRow } from '@bionodulo/contract';
import {
  cloudWorkflowRevision,
  cloudWorkflowStored,
  createCloudWorkflow,
  getCloudWorkflow,
  listCloudWorkflows,
  rowToWorkflow,
  saveCloudWorkflow,
  WebsiteApiError,
  workflowDefinition,
  type CloudWriteContext,
} from '../../api/website';
import i18n from '../../i18n';
import { logError } from '../../state/logging';
import type { Workflow } from '../../types';
import { auditFlags, saveMarks, type SaveMarks } from '../auditLog/saveMarks';
import { roomRule, type DocumentBaseline, type SaveStatus, type WorkflowDocuments } from './documents';
import { inLinkOrder } from '../../utils/inputLinks';
import { createRequestId, isSubstantiveDraft, normalizeWorkflow, workflowSaveKey, type OpenWorkflow } from './openWorkflow';
import { stableJson } from '../../utils/stableJson';

/**
 * A tab whose content is not confirmed saved: waiting, on its way, refused, or
 * still getting its row. An error is a conflict when the row holds someone
 * else's newer content, and `gone` when the row was deleted.
 */
export type CloudSaveState = {
  key: string; phase: 'pending' | 'saving' | 'error' | 'creating'; conflict?: boolean; gone?: boolean;
};
export type CloudSaveStates = Readonly<Record<string, CloudSaveState>>;

const CLOUD_DRAFTS_KEY = 'bionodulo.cloud.drafts';
const SAVE_DELAY_MS = 1200;
// How often one save is sent again after its row turned out to have moved
// without a conflict. In a live room every participant saves each change.
const MAX_RESENDS = 3;
/**
 * How long a refused save in a live room waits for the stamp of the colleague
 * whose save moved the row: the stamp travels through the room and can arrive
 * some moments after the refusal. The time is counted for each revision of
 * the row anew: a row that was saved again while a stamp was waited for gets
 * the whole of it from the moment it was read.
 */
export const STAMP_WAIT_MS = 2000;
const STAMP_LOOK_MS = 100;
/**
 * True: in a live room every row counts as a save of the room, also one that
 * was saved from outside it, and the last writer wins without a question.
 */
export const LIVE_ROOM_WINS = false;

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

// Two independent 32-bit hashes and the length: enough to tell content apart,
// not a defence against someone constructing a collision.
export function digest(text: string): string {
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
 * Nor has a row saved before links had a place the places its tab gives them.
 * It is short, so a tab can remember every write whose outcome it does not
 * know.
 */
export function storedContentId(saveKey: string): string {
  const stored = storedWorkflow(saveKey);
  return digest(stableJson([stored.name, stored.description || null, workflowDefinition(stored)]));
}

/** The workflow a row holds once it has stored the content with this save key, as the row is read back. It has no id. */
function storedWorkflow(saveKey: string): Workflow {
  const sent = JSON.parse(saveKey) as { name: string; description: string | null; definition: WorkflowRow['definition'] };
  const stored = rowToWorkflow({
    id: '', name: sent.name.trim(), description: sent.description?.trim() || null, definition: sent.definition,
  });
  return { ...stored, edges: inLinkOrder(stored.edges) };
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
  /**
   * The account and team the editor is at now, as its newest render says,
   * committed or not. A queue of any other scope acts on nothing, and acts
   * again when a change that was never committed is undone.
   */
  currentScope(): string | null;
  /** Gives an open draft the key its creation request is sent under. */
  setRequestId(draftId: string, requestId: string): void;
  /** The draft's row exists: its tab goes on under the row's id. `closed` when the user closed the draft meanwhile. */
  onCreated(draftId: string, rowId: string, closed: boolean): void;
}

/** The rows of the open tabs, for what reads and replaces them beside the saves (features/versions). */
export interface CloudRows {
  queue: CloudSaveQueue;
  /**
   * The row's content replaces the tab's, as one undo step, and goes to the
   * tab's open room. `elsewhere`: the person did not ask for it.
   */
  adopt: (row: Workflow, revision?: string, elsewhere?: boolean) => void;
}

/** What a queue leaves behind for the next queue of the same account and team. */
export interface ParkedQueue {
  serverIds: Set<string>;
  baselines: Map<string, DocumentBaseline>;
  states: CloudSaveStates;
  createdIds: Map<string, string>;
  closedDraftIds: Set<string>;
  /** Per row, the content of the writes whose outcome was not known when the queue stopped. */
  sent: Map<string, Map<string, SaveMarks>>;
  /** The rows that hold links their tabs leave out. */
  rowDiffers: Set<string>;
  conversions: Map<string, Conversion[]>;
}

/** What a row holds, and the same as the editor brought it up to date. */
type Conversion = readonly [stored: unknown, now: Workflow];

export class CloudSaveQueue {
  /** What LIVE_ROOM_WINS says, where a test can try the other answer. */
  static liveRoomWins = LIVE_ROOM_WINS;
  private retired = false;
  private readonly serverIds = new Set<string>();
  private readonly timers = new Map<string, ReturnType<typeof setTimeout>>();
  private readonly scheduledKeys = new Map<string, string>();
  // Tabs whose debounced saves wait (see hold), and what each scheduled save sends.
  private readonly holds = new Map<string, number>();
  private readonly sends = new Map<string, () => void>();
  // Tabs whose next change is sent at once (see setApart).
  private readonly atOnce = new Set<string>();
  private readonly queuedKeys = new Map<string, string>();
  private readonly chains = new Map<string, Promise<void>>();
  private readonly latestKeys = new Map<string, string>();
  // Per row, the content the row may hold without that being someone else's
  // change: every write sent since its revision was last confirmed (a write
  // can be stored and its answer lost, so a refusal of the next one may be
  // about this tab's own earlier write), and what the tab's room is known to
  // have left in the row when the tab left it. With the marks it was sent with.
  private readonly sent = new Map<string, Map<string, SaveMarks>>();
  // Rows that hold links their tab leaves out: not what the tab's saved state says.
  private readonly rowDiffers = new Set<string>();
  // Per row in an older form, what opening it changed: the save that writes it says so.
  private readonly conversions = new Map<string, Conversion[]>();
  // Per row that holds a row of a sample sheet, the workflow it held before the sheet, with its save key.
  private readonly sheetOver = new Map<string, readonly [key: string, own: OpenWorkflow]>();
  // Rows that were deleted while their tab was open.
  private readonly gone = new Set<string>();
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

  /**
   * False while the editor is at another account or team, once the queue was
   * disposed, or once the editor is gone: nothing may be written or shown for
   * this queue then.
   */
  alive(): boolean {
    return !this.retired && this.host.isMounted() && this.host.currentScope() === this.scope;
  }

  dispose(): void {
    this.retired = true;
    for (const timer of this.timers.values()) clearTimeout(timer);
    this.timers.clear();
    this.sends.clear();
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
      return current && current.key === state.key && current.phase === state.phase
        && current.conflict === state.conflict && current.gone === state.gone ? previous : { ...previous, [id]: state };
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
    if (this.gone.has(id)) return { key, phase: 'error', gone: true };
    return this.documents.isConflicted(id) ? { key, phase: 'error', conflict: true } : { key, phase: 'error' };
  }

  private clearTimer(id: string): void {
    const timer = this.timers.get(id);
    if (timer) clearTimeout(timer);
    this.timers.delete(id);
    this.sends.delete(id);
    this.scheduledKeys.delete(id);
  }

  // --- Rows ----------------------------------------------------------------

  isServerBacked(id: string): boolean {
    return this.serverIds.has(id);
  }

  /** The tab's row was deleted: the tab holds a draft that waits for the user to save it as a new workflow. */
  isGone(id: string): boolean {
    return this.gone.has(id);
  }

  /**
   * A row this session read or was handed: the content it came with is its
   * saved state. With `rowDiffers` the row holds links the tab leaves out.
   * `received` is the row as it was read.
   */
  trackServerRow(wf: OpenWorkflow, revision?: string, rowDiffers = false, received?: Workflow): void {
    this.serverIds.add(wf.id);
    this.noteRowDiffers(wf, rowDiffers, received);
    this.documents.markSaved(wf.id, workflowSaveKey(wf), revision);
  }

  private noteRowDiffers(wf: OpenWorkflow, differs: boolean, received?: Workflow): void {
    this.rowIsAsHeld(wf.id);
    if (differs) this.rowDiffers.add(wf.id);
    const definition = received && cloudWorkflowStored(received);
    if (definition && stableJson(definition) !== stableJson(JSON.parse(JSON.stringify(workflowDefinition(wf))))) {
      this.noteConversion(wf.id, { ...definition, name: wf.name, description: wf.description }, wf);
    }
  }

  /** The editor brought a tab up to date: what its row holds, or the tab held, is another form of what it holds now. */
  noteConversion(id: string, stored: unknown, now: Workflow): void {
    this.conversions.set(id, [...this.conversions.get(id) ?? [], [stored, now]]);
  }

  private rowIsAsHeld(id: string): void {
    this.rowDiffers.delete(id);
    this.conversions.delete(id);
  }

  /** Whether the next save writes a change of the editor's own, which the audit log is not to put down to the person. */
  private async bringsUpToDate(id: string): Promise<boolean> {
    const conversions = this.conversions.get(id);
    if (!conversions) return false;
    try {
      const { workflowChanges } = await import('../auditLog/workflowChanges');
      return conversions.some(([stored, now]) => workflowChanges(stored, now) !== null);
    } catch {
      return false;
    }
  }

  /** The row holds the content with this key, and the tab knows it: nothing has to be written. */
  private rowHolds(id: string, key: string): boolean {
    return this.documents.savedKey(id) === key && !this.documents.isConflicted(id) && !this.rowDiffers.has(id);
  }

  /** Unsaved against the row, or with a save still on its way. */
  isDirty(wf: OpenWorkflow): boolean {
    return this.documents.savedKey(wf.id) !== workflowSaveKey(wf) || this.queuedKeys.has(wf.id);
  }

  /** A save of the tab is on its way, or waits behind one that is. */
  isSaving(id: string): boolean {
    return this.queuedKeys.has(id);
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
      sent: new Map([...this.sent].map(([id, contents]) => [id, new Map(contents)])),
      rowDiffers: new Set(this.rowDiffers), conversions: new Map(this.conversions),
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
    for (const [id, contents] of parked?.sent ?? []) this.sent.set(id, new Map(contents));
    for (const id of parked?.rowDiffers ?? []) this.rowDiffers.add(id);
    for (const [id, conversions] of parked?.conversions ?? []) this.conversions.set(id, conversions);
    const states: Record<string, CloudSaveState> = { ...parked?.states };
    for (const [id, state] of Object.entries(states)) {
      if (state.gone) this.gone.add(id);
    }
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
        // A deleted row is not created again by itself: the state follows the
        // content until the user saves it as a new workflow.
        if (this.gone.has(id) && !this.createRequests.has(id)) this.setState(id, this.failed(id, key));
        else if (restored && isSubstantiveDraft(wf)) {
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
      // The person took it back before it was saved.
      if (saved) saveMarks.saved(id, saveMarks.of(id));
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
    // Read with the content: what the assistant makes while this waits belongs to the next save.
    const marks = saveMarks.of(id);
    this.sends.set(id, () => { void this.enqueue(wf, key, marks).catch(() => undefined); });
    this.timers.set(id, setTimeout(() => {
      this.timers.delete(id);
      if (!this.holds.has(id)) this.send(id);
    }, this.atOnce.delete(id) || immediate ? 0 : SAVE_DELAY_MS));
  }

  /** Sends the scheduled save of the tab, if there is one. */
  private send(id: string): void {
    const send = this.sends.get(id);
    this.clearTimer(id);
    send?.();
  }

  /** What waits is sent as it is, and the tab's next change at once (see the documents' setApart). */
  setApart(id: string): void {
    if (!this.holds.has(id)) this.send(id);
    this.atOnce.add(id);
  }

  /**
   * Keeps the tab's debounced saves back until the returned function is
   * called: one that falls due meanwhile stays scheduled and is sent then,
   * unless a newer edit took its place. For a run whose definition was saved
   * into the tab's row and is still to be read there. A save that is asked for
   * (saveNow) is not kept back.
   */
  hold(id: string): () => void {
    this.holds.set(id, (this.holds.get(id) ?? 0) + 1);
    let held = true;
    return () => {
      if (!held) return;
      held = false;
      const others = (this.holds.get(id) ?? 1) - 1;
      if (others > 0) {
        this.holds.set(id, others);
        return;
      }
      this.holds.delete(id);
      // One that is not due yet keeps its time.
      if (!this.timers.has(id)) this.send(id);
    };
  }

  /**
   * Saves this content ahead of the debounce and reports the outcome, behind
   * any save of the tab already on its way. A run must not start from a row
   * that does not hold what is on screen. A row that already holds it is not
   * written again: every write moves the row's revision, which everyone else
   * who has the workflow open would then have to catch up with. `sheetRow`: see
   * saveSheetRow.
   */
  saveNow(wf: OpenWorkflow, sheetRow = false): Promise<void> {
    if (!this.alive()) return Promise.resolve();
    const id = wf.id;
    if (!this.serverIds.has(id)) {
      if (this.gone.has(id)) return Promise.reject(new Error(i18n.t('cloudSave.deletedMessage')));
      if (!this.writeContext) return Promise.reject(new Error('Cloud write identity unavailable'));
      return saveCloudWorkflow(wf, this.writeContext).then(() => undefined);
    }
    const key = workflowSaveKey(wf);
    if (this.rowHolds(id, key) && !this.queuedKeys.has(id)) return Promise.resolve();
    this.latestKeys.set(id, key);
    this.clearTimer(id);
    this.setState(id, { key, phase: 'pending' });
    // A sheet's row holds nothing of what others or the assistant did since: their marks wait for the tab's own save.
    return this.enqueue(wf, key, sheetRow ? {} : saveMarks.of(id), sheetRow);
  }

  /**
   * Saves a row of a sample sheet in the place of the tab's `own` content, for
   * its run. The audit log is told that it is one, and so it is when the tab's
   * own content comes back: neither is an edit of the person's. What the person
   * did edit is saved first, apart, so that no such save hides it (see put).
   */
  async saveSheetRow(row: OpenWorkflow, own: OpenWorkflow): Promise<void> {
    const key = workflowSaveKey(own);
    if (this.sheetOver.get(row.id)?.[0] !== key) {
      await this.saveNow(own);
      this.sheetOver.set(row.id, [key, own]);
    }
    await this.saveNow(row, true);
  }

  /** The user asked again for a save that failed. */
  retry(wf: OpenWorkflow): void {
    if (this.serverIds.has(wf.id)) this.schedule(wf, true);
    else void this.create(wf, true);
  }

  // Writes of one tab finish in edit order even if a slower request overlaps
  // the next debounce. The returned promise rejects when this write failed;
  // the chain itself never does.
  private enqueue(wf: OpenWorkflow, key: string, marks: SaveMarks, sheetRow = false): Promise<void> {
    const id = wf.id;
    this.queuedKeys.set(id, key);
    const outcome = (this.chains.get(id) ?? Promise.resolve()).then(() => this.put(wf, key, marks, sheetRow));
    this.chains.set(id, outcome.catch(() => undefined));
    return outcome;
  }

  private async put(wf: OpenWorkflow, key: string, marks: SaveMarks, sheetRow: boolean): Promise<void> {
    const id = wf.id;
    if (!this.alive()) return;
    let taken: ReturnType<WorkflowDocuments['takenByOthers']['lostBy']> | undefined;
    try {
      // The row turned out to be deleted while this write waited.
      if (this.gone.has(id)) throw new Error(i18n.t('cloudSave.deletedMessage'));
      // An earlier write of the same content was confirmed while this one waited.
      if (this.rowHolds(id, key)) {
        if (this.latestKeys.get(id) === key) this.clearStates([id]);
        return;
      }
      if (this.latestKeys.get(id) === key && this.states[id]?.key === key) this.setState(id, { key, phase: 'saving' });
      const converted = this.conversions.has(id) && await this.bringsUpToDate(id);
      if (!this.alive()) return;
      taken = this.documents.takenByOthers.lostBy(wf);
      for (let resends = 0; ;) {
        const expected = this.documents.updatedAt(id);
        const own = this.sheetOver.get(id);
        const sheet = sheetRow || own?.[0] === key;
        // The row holds a row of a sheet, and this is an edit: saved over it, the audit log would put the sheet's
        // values down to whoever made the edit. What was there before the sheet goes back first, as the sheet's.
        const back = !sheet && own?.[0] !== this.documents.savedKey(id) && own;
        try {
          if (!this.writeContext) throw new Error('Cloud write identity unavailable');
          if (this.documents.isConflicted(id)) throw new Error(i18n.t('cloudSave.conflictMessage'));
          // A save before this one may have taken them along.
          const left = back ? {} : saveMarks.left(id, marks);
          const [sendKey, send] = back || [key, wf];
          this.expect(id, storedContentId(sendKey), left);
          const row = await saveCloudWorkflow(send, {
            ...this.writeContext, expectedUpdatedAt: expected,
            ...(back ? { audit: { sheet: true } } : { ...(taken.lost && { takenByOthers: true }), audit: auditFlags(left, { converted, sheet }) }),
          });
          if (!this.alive()) return;
          this.confirm(id, sendKey, row?.updatedAt);
          if (!back) break;
        } catch (error) {
          if (!this.alive()) return;
          logError('cloud.workflows.save', error);
          const refused = expected !== undefined && error instanceof WebsiteApiError && error.status === 409;
          const outcome = refused ? await this.settleRefusal(id, key, expected, resends < MAX_RESENDS)
            : error instanceof WebsiteApiError && error.status === 404 && await this.rowIsGone(id) ? 'gone' : 'failed';
          if (!this.alive()) return;
          if (outcome === 'stored') break;
          if (outcome === 'gone') {
            this.release(id, key);
            throw new Error(i18n.t('cloudSave.deletedMessage'));
          }
          if (outcome === 'failed') {
            // The state follows the newest content, which may have gone back to
            // this write's while a later edit was pending.
            if (this.latestKeys.get(id) === key) this.setState(id, this.failed(id, key));
            throw error;
          }
          resends += 1;
        }
      }
      // Whatever key the state holds: the content may have gone back to this
      // write's while a later edit was pending.
      if (this.latestKeys.get(id) === key) this.clearStates([id]);
      saveMarks.saved(id, marks);
      if (!sheetRow) this.sheetOver.delete(id);
    } catch (error) {
      taken?.giveBack();
      throw error;
    } finally {
      if (this.alive() && this.queuedKeys.get(id) === key) this.queuedKeys.delete(id);
    }
  }

  /** The row may hold this content without that being someone else's change. */
  private expect(id: string, held: string, marks: SaveMarks = {}): void {
    const contents = this.sent.get(id) ?? new Map<string, SaveMarks>();
    contents.set(held, marks);
    this.sent.set(id, contents);
  }

  /**
   * Whether a save answered "not found" because the row is gone. The team's
   * list is asked, and only a list that could be read and does not name the
   * row says so: an answer from anything but the website (a deployment being
   * swapped, a proxy) must not turn a saved workflow into a draft.
   */
  private async rowIsGone(id: string): Promise<boolean> {
    try {
      return !(await listCloudWorkflows()).some(row => row.id === id);
    } catch {
      return false;
    }
  }

  /**
   * Something else about the tab's row (a run) was answered "not found". When
   * the team's list confirms that the row is gone, the tab is a draft from
   * here on, as after a save that met a deleted row.
   */
  async noteMissingRow(wf: OpenWorkflow): Promise<void> {
    if (!this.alive() || !this.serverIds.has(wf.id) || !await this.rowIsGone(wf.id) || !this.alive()) return;
    const key = workflowSaveKey(wf);
    this.latestKeys.set(wf.id, key);
    this.release(wf.id, key);
  }

  /**
   * The tab's row was deleted. The tab is a draft from here on: it is kept in
   * this browser like any draft, nothing more is sent for the old row, and it
   * gets a new row when the user asks for one.
   */
  private release(id: string, key: string): void {
    this.serverIds.delete(id);
    this.gone.add(id);
    this.createFailed.add(id);
    this.sent.delete(id);
    this.rowIsAsHeld(id);
    this.clearTimer(id);
    this.setState(id, this.failed(id, this.latestKeys.get(id) ?? key));
  }

  /** The row holds the content with this key at this revision: the saved state from here on, so an Undo to an older state is unsaved again. */
  private confirm(id: string, key: string, revision: string | undefined): void {
    this.sent.delete(id);
    this.rowIsAsHeld(id);
    this.documents.markSaved(id, key, revision);
    if (!this.documents.isShared(id)) this.documents.settleRoom(id);
  }

  /**
   * The tab's saves name this revision from here on. Nothing it sent against
   * an older one can still be stored. `rowKey` is what the row holds there: if
   * that is not what the tab last saved, it is the tab's saved state now, and
   * the tab is unsaved until it has written what it holds.
   */
  private rebase(id: string, revision: string, rowKey: string): void {
    this.sent.delete(id);
    this.rowIsAsHeld(id);
    const savedKey = this.documents.savedKey(id);
    const moved = savedKey !== undefined && (savedKey === rowKey || storedContentId(savedKey) === storedContentId(rowKey));
    this.documents.rebase(id, revision, moved ? undefined : rowKey);
  }

  /**
   * The website refused a save because the row is not at the revision the
   * save named. The row is read again to see who moved it:
   * - nobody (the website also answers 409 to a changed sign-in): a failed save;
   * - this tab, with a write whose answer never arrived, or a write that left
   *   the content as this tab last saved it: the tab goes on from the row's
   *   revision;
   * - the tab's room (roomsRow): the tab holds that save, or all it changed,
   *   and goes on from the row's revision. What is sent again is the content
   *   this save was made of; an edit made since is in the tab and follows with
   *   the tab's next save;
   * - anyone else: a conflict.
   */
  private async settleRefusal(id: string, key: string, expected: string, mayResend: boolean): Promise<'stored' | 'resend' | 'failed'> {
    let row: Workflow;
    try {
      row = await getCloudWorkflow(id);
    } catch {
      return 'failed';
    }
    const current = () => this.alive() && this.documents.updatedAt(id) === expected;
    if (!current()) return 'failed';
    if (!cloudWorkflowRevision(row) || sameInstant(cloudWorkflowRevision(row), expected)) return 'failed';
    const sent = storedContentId(key);
    if (storedContentId(workflowSaveKey(row)) !== sent && !this.isOwnContent(id, storedContentId(workflowSaveKey(row)))) {
      // Somebody else saved over the row of a sheet: there is nothing to put back.
      this.sheetOver.delete(id);
      const rooms = await this.roomsRow(id, key, row, current);
      if (!current()) return 'failed';
      if (!rooms) {
        this.documents.setConflicted(id);
        return 'failed';
      }
      row = rooms;
    }
    const revision = cloudWorkflowRevision(row)!;
    const rowKey = workflowSaveKey(row);
    if (storedContentId(rowKey) === sent) {
      this.confirm(id, key, revision);
      return 'stored';
    }
    if (!mayResend) return 'failed';
    // An earlier save whose answer was lost took its marks along.
    saveMarks.saved(id, this.sent.get(id)?.get(storedContentId(rowKey)) ?? {});
    this.rebase(id, revision, rowKey);
    return 'resend';
  }

  /**
   * Whether the row, read after a refusal, is a save of the tab's room.
   * Resolves to the row the tab goes on from, or to null when nothing shows
   * that it is, and when `current` says that the question is moot.
   *
   * It is the room's save when the stamp the tab knows is at the row's
   * revision: the saver's bound tab wrote it after that save was confirmed,
   * into the document its edits went into, so this tab holds that save and
   * what was done since. A stamp later than the row means that the row has
   * been saved again since it was read, so it is read once more. Only a stamp
   * that was here before that reading was sent can be held against its
   * answer: a true one names a save the answer must show, so if it is later
   * than the row that comes back, it names no save of this row (a guest with
   * a changed client can write one) and does not make it the room's. A stamp
   * that came while the answer was on its way says nothing against it: the
   * save it names can be newer than the answer, so the row is read once more.
   *
   * The row is as good as the room's save when the tab holds everything the
   * row changed (holdsRow), which covers a colleague who saved and left the
   * room before their stamp could be written. That is asked only of a tab
   * that took content from a room and is not at a revision from before the
   * stamp it knows (a made-up later stamp therefore rules it out too): such a
   * tab's last save says nothing about who changed what since, and only the
   * stamp counts for it.
   *
   * In a live room the stamp of a colleague's save may still be on its way,
   * so it is waited for, STAMP_WAIT_MS at most. The row may be saved again
   * during that wait: it is read once more and judged anew, so the resend
   * does not name a revision that is already gone. A row at a newer revision
   * gets a wait of its own, since its stamp set out later than the one that
   * just came: in a busy session one time for the whole refusal would leave
   * the newest row a fraction of it, and a healthy room would end in a
   * conflict. The waits cannot follow one another without cause: a newer
   * revision is a save somebody made, and the same revision read again goes
   * on with the time it has left.
   */
  private async roomsRow(id: string, key: string, row: Workflow, current: () => boolean): Promise<Workflow | null> {
    let until = Date.now() + STAMP_WAIT_MS;
    for (;;) {
      const revision = cloudWorkflowRevision(row);
      if (!revision) return null;
      if (CloudSaveQueue.liveRoomWins && this.documents.isShared(id)) return row;
      const rule = roomRule.current;
      if (!rule) return null;
      if (rule.stampedAt(this.documents.roomStamp(id)?.revision, revision) || this.holdsRowsChanges(id, key, row)) return row;
      while (rule.newestOf(revision, this.documents.roomStamp(id)) !== 'room') {
        if (!this.documents.isShared(id) || Date.now() >= until) return null;
        await new Promise(resolve => { setTimeout(resolve, STAMP_LOOK_MS); });
        if (!current()) return null;
      }
      const before = this.documents.roomStamp(id)?.revision;
      let again: Workflow;
      try {
        again = await getCloudWorkflow(id);
      } catch {
        return null;
      }
      if (!current()) return null;
      const stamp = this.documents.roomStamp(id)?.revision;
      const now = cloudWorkflowRevision(again);
      if (rule.stampedAt(stamp, now)) return again;
      // A stamp that was here before the row was asked for, ahead of the row as it is.
      if (!now || (rule.newestOf(now, { revision: before ?? '' }) === 'room' && !rule.stampedAt(before, now))) return null;
      // Judged anew: saved once more, past the stamp, or behind a stamp that overtook the answer.
      if (!sameInstant(now, revision)) until = Date.now() + STAMP_WAIT_MS;
      row = again;
    }
  }

  /** Whether the content being saved holds everything this row changed since the tab's last save (see roomsRow). */
  private holdsRowsChanges(id: string, key: string, row: Workflow): boolean {
    const savedKey = this.documents.savedKey(id);
    return savedKey !== undefined && this.documents.isRoomFed(id) && Boolean(roomRule.current?.tabHoldsRow(
      this.documents.roomStamp(id), this.documents.updatedAt(id),
      storedWorkflow(savedKey), storedWorkflow(key), storedWorkflow(workflowSaveKey(row)),
    ));
  }

  /**
   * Whether a row holding this content holds a write of the tab whose outcome
   * is not known, the last save of the room the tab left, or what the tab
   * last saved. The last does not count for a tab that took content from a
   * room: what it last saved may be older than the room's saves, and a row
   * that looks like it can be a colleague's deliberate return to that state.
   */
  private isOwnContent(id: string, held: string): boolean {
    if (this.sent.get(id)?.has(held)) return true;
    const savedKey = this.documents.savedKey(id);
    return !this.documents.isRoomFed(id) && savedKey !== undefined && storedContentId(savedKey) === held;
  }

  /**
   * A newer revision of the row was seen that holds nothing new to the tab:
   * what the tab holds, or what it saved or sent itself. The tab goes on from
   * that revision. False when the row holds anything else.
   */
  goesOnFrom(wf: OpenWorkflow, row: Workflow, revision: string): boolean {
    const { id } = wf;
    if (this.documents.isConflicted(id)) return false;
    const key = workflowSaveKey(wf);
    const rowKey = workflowSaveKey(row);
    const held = storedContentId(rowKey);
    if (storedContentId(key) === held) {
      // A save whose answer was lost took its marks along.
      saveMarks.saved(id, this.sent.get(id)?.get(held) ?? {});
      this.confirm(id, key, revision);
      this.clearTimer(id);
      this.clearStates([id]);
      return true;
    }
    if (!this.isOwnContent(id, held)) return false;
    this.rebase(id, revision, rowKey);
    return true;
  }

  /** A newer revision of the row was seen while the tab holds unsaved changes: a conflict, unless the tab goes on from it. */
  meetNewerRow(wf: OpenWorkflow, row: Workflow, revision: string): void {
    if (!this.goesOnFrom(wf, row, revision)) this.markConflict(wf);
  }

  /**
   * A run was refused because the row is not at the revision the tab is based
   * on. Resolves to a revision at which the row holds this content, so the run
   * can be submitted against it:
   * - the row's own, if the row only moved;
   * - the revision of a write of this content made first, if the row holds a
   *   save of the tab's room (roomsRow, as for a refused save), the last save
   *   of the room the tab left, or an earlier write of the tab itself. The run
   *   is never submitted against content the tab does not hold.
   * Resolves to null when the tab itself has saved something else since: the
   * refusal stands, and nothing is wrong with the tab. Otherwise the tab is in
   * conflict and the run is not started. Rejects when the write failed.
   */
  async revisionForRun(wf: OpenWorkflow): Promise<string | null> {
    const id = wf.id;
    const key = workflowSaveKey(wf);
    // Behind the tab's writes, and behind the read that settles a room it just left.
    await (this.chains.get(id) ?? Promise.resolve());
    let row: Workflow | null = await getCloudWorkflow(id);
    const current = () => this.alive() && this.documents.savedKey(id) === key;
    if (!current()) return null;
    const sent = storedContentId(key);
    if (cloudWorkflowRevision(row) && !this.documents.isConflicted(id)) {
      const held = storedContentId(workflowSaveKey(row));
      if (held !== sent && !this.isOwnContent(id, held)) {
        row = await this.roomsRow(id, key, row, current);
        if (!current()) return null;
      }
      const revision = row && cloudWorkflowRevision(row);
      if (row && revision && !this.documents.isConflicted(id)) {
        const rowKey = workflowSaveKey(row);
        this.rebase(id, revision, rowKey);
        if (storedContentId(rowKey) === sent) return revision;
        await this.saveNow(wf, this.sheetOver.has(id));
        if (!current()) return null;
        return this.documents.updatedAt(id) ?? null;
      }
    }
    this.markConflict(wf);
    throw new Error(i18n.t('cloudSave.runStaleMessage'));
  }

  /**
   * Names the tab that is in a live room with other people, or none. A tab
   * that leaves its room reads the row, so its next save is checked against
   * that: what the room's stamp shows to be the room's last save may be
   * replaced, and any other change is judged when that save is refused.
   */
  setShared(id: string | null): void {
    const previous = this.documents.shared();
    this.documents.setShared(id);
    if (previous && previous !== id && this.alive() && this.serverIds.has(previous)) void this.leaveRoom(previous);
  }

  /**
   * Settles the room a tab has left, behind the tab's writes, so none of them
   * names a revision this read is about to replace. From here on the tab is
   * checked like any other, once the row is known to be the room's (its stamp
   * is at the row's revision) and the tab holds nothing that is not saved.
   * A row that only moved hands the tab its revision. A row that holds
   * something else holds the room's last save, in the form of whoever made
   * it: the tab stays at its own revision, and its next save or run may
   * replace exactly that content.
   *
   * Otherwise the tab stays marked as fed by its room, and its next refused
   * save is judged as in a room (roomsRow): a colleague who edited and left
   * may still save what this tab already holds, and a row the stamp does not
   * cover may hold a change from outside the room. Such a row hands the tab
   * its revision only while the tab still holds its last save, so that no
   * edit made on the room's content goes over a deliberate return to that
   * state.
   */
  private leaveRoom(id: string): Promise<void> {
    const left = (this.chains.get(id) ?? Promise.resolve()).then(async () => {
      if (!this.alive() || this.documents.isShared(id) || !this.documents.isRoomFed(id)) return;
      const expected = this.documents.updatedAt(id);
      let row: Workflow | null = null;
      try {
        row = await getCloudWorkflow(id);
      } catch (error) {
        logError('cloud.workflows.revision', error);
      }
      if (!this.alive() || this.documents.isShared(id)) return;
      const revision = row && cloudWorkflowRevision(row);
      const rooms = Boolean(revision && roomRule.current?.stampedAt(this.documents.roomStamp(id)?.revision, revision));
      const savedKey = this.documents.savedKey(id);
      const latest = this.latestKeys.get(id);
      const unedited = latest === undefined || latest === savedKey;
      if (row && revision && this.documents.updatedAt(id) === expected && !this.documents.isConflicted(id)) {
        const rowKey = workflowSaveKey(row);
        const held = storedContentId(rowKey);
        if (savedKey !== undefined && storedContentId(savedKey) === held) {
          if (rooms || unedited) this.rebase(id, revision, rowKey);
        } else if (rooms) this.expect(id, held);
      }
      if (rooms && unedited) this.documents.settleRoom(id);
    });
    this.chains.set(id, left);
    return left;
  }

  /**
   * The tab was bound to its room, which holds the row as it was saved at
   * `held` and what was done since. A save that was refused while the room's
   * content was on its way left the tab in conflict with a save that is in the
   * tab now, so there is nothing left to choose: the row's content becomes the
   * saved state, and what the tab holds is sent like any edit. Behind the tab's
   * writes, since one of them may be the refused one.
   *
   * The conflict stays when the row is at another revision, and when it cannot
   * be read. A later one somebody outside the room saved; an earlier one means
   * that `held` names no save of this row, which a guest with a changed client
   * can write into the room. So the two must be the same moment here: a stamp
   * later than the row just read cannot be true.
   */
  settleWithRoom(id: string, held: string): Promise<void> {
    const settled = (this.chains.get(id) ?? Promise.resolve()).then(async () => {
      if (!this.alive() || !this.serverIds.has(id) || !this.documents.isConflicted(id)) return;
      let row: Workflow;
      try {
        row = await getCloudWorkflow(id);
      } catch (error) {
        logError('cloud.workflows.revision', error);
        return;
      }
      // The person may have loaded the newer revision meanwhile.
      if (!this.alive() || !this.documents.isConflicted(id)) return;
      const revision = cloudWorkflowRevision(row);
      if (!revision || !roomRule.current?.stampedAt(held, revision)) return;
      this.sent.delete(id);
      // The saved state is the row as it was read, with any link the tab leaves out.
      this.rowIsAsHeld(id);
      this.documents.restoreBaseline(id, { savedKey: workflowSaveKey(row), updatedAt: revision, conflict: false, rebased: true });
      // The row was just read: alone in its room, the tab meets a later save as a conflict again.
      if (!this.documents.isShared(id)) this.documents.settleRoom(id);
      this.clearStates([id]);
    });
    this.chains.set(id, settled);
    return settled;
  }

  /**
   * The row's newer content replaces the tab's: it is the saved state now, and
   * nothing of the older content is sent. The rest as in trackServerRow.
   */
  adopt(remote: OpenWorkflow, revision?: string, rowDiffers = false, received?: Workflow): void {
    const id = remote.id;
    this.noteRowDiffers(remote, rowDiffers, received);
    this.clearTimer(id);
    this.latestKeys.set(id, workflowSaveKey(remote));
    this.sent.delete(id);
    this.sheetOver.delete(id);
    this.documents.markSaved(id, workflowSaveKey(remote), revision);
    if (!this.documents.isShared(id)) this.documents.settleRoom(id);
    this.clearStates([id]);
  }

  /** A newer revision of the row exists that this tab does not hold: what it holds is kept, and no longer sent. */
  markConflict(wf: OpenWorkflow): void {
    this.clearTimer(wf.id);
    this.sheetOver.delete(wf.id);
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
      // A deleted workflow stays one, also when its copy could not start.
      this.setState(draftId, this.failed(draftId, key));
      return undefined;
    }
    if (!wf.cloudRequestId) this.host.setRequestId(draftId, draft.cloudRequestId);
    this.setState(draftId, { key, phase: 'creating' });
    const marks = saveMarks.of(draftId);
    const request = createCloudWorkflow(draft.name || i18n.t('common.untitled'), {
      clientRequestId: draft.cloudRequestId, workflow: draft, ...this.writeContext, audit: auditFlags(marks),
    }).then(created => {
      if (!this.alive()) return;
      const rowId = created.id;
      if (!rowId) throw new Error('Cloud workflow has no ID');
      this.createdIds.set(draftId, rowId);
      this.serverIds.add(rowId);
      this.gone.delete(draftId);
      // The tab keeps its undo steps under the row's id; what the row holds is
      // its saved state, so edits made meanwhile are saved next.
      this.documents.rename(draftId, rowId);
      saveMarks.saved(draftId, marks);
      saveMarks.rename(draftId, rowId);
      this.documents.markSaved(rowId, workflowSaveKey(created), cloudWorkflowRevision(created));
      this.host.onCreated(draftId, rowId, this.closedDraftIds.has(draftId));
      this.clearStates([draftId]);
    }).catch(err => {
      if (!this.alive()) return;
      this.createFailed.add(draftId);
      logError('cloud.workflows.createDraft', err);
      this.setState(draftId, this.failed(draftId, key));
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
      this.gone.delete(id);
      this.clearTimer(id);
      this.latestKeys.delete(id);
      this.sent.delete(id);
      this.sheetOver.delete(id);
    }
    writeCloudDrafts(this.draftKey, readCloudDrafts(this.draftKey).filter(wf => !ids.has(wf.id)));
    this.clearStates(ids);
  }
}
