// What every open workflow tab keeps besides its content: the undo steps, the
// state it was last saved in, the revision of its cloud row and the camera it
// was left at. A tab keeps all of it while it is open, so switching tabs loses
// nothing, and the unsaved mark belongs to the tab that was edited.

import { useSyncExternalStore } from 'react';
import type { Workflow } from '../../types';
import { browserStorageKey, LOCAL_BROWSER_STORAGE_SCOPE, type BrowserStorageScope } from '../../utils/browserStorageScope';
import { foreignContent } from '../runs/foreignContent';

export type DocumentViewport = { x: number; y: number; scale: number };

export type WorkflowHistorySnapshot = Pick<Workflow, 'nodes' | 'edges' | 'parameters'> & {
  viewport?: DocumentViewport;
};

/** How far the open content is from being stored: in the cloud row, or in this browser for a local workflow. */
export type SaveStatus = 'saved' | 'saving' | 'error' | 'conflict';

/** What a save compares against and names: the saved content, the row revision, and whether that revision was overtaken. */
export interface DocumentBaseline {
  savedKey?: string;
  updatedAt?: string;
  conflict: boolean;
  /**
   * The revision was read from the row and the tab moved onto it (rebase),
   * with the content the row held there when that was something else: no save
   * or load of this tab is confirmed at it. Absent after the next one that is.
   */
  rebased?: true;
}

type ViewportReader = () => DocumentViewport | undefined;

const MAX_SNAPSHOTS = 50;
const MAX_HISTORIES = 20;
const MAX_VIEWPORTS = 200;
const MAX_RENAMES = 200;
const VIEWPORT_STORE_KEY = 'bionodulo.viewport.byWorkflow';
// What refers to a tab by its id outlives a reload (an assistant's proposal is
// kept with its chat), so the ids drafts had before they got their rows are
// kept in this browser too, for each account apart (browserStorageKey); the
// local editor's under the key itself.
const RENAMES_STORE_KEY = 'bionodulo.workflow.renamedDrafts';

function snapshot(workflow: Workflow): WorkflowHistorySnapshot {
  return { nodes: workflow.nodes, edges: workflow.edges, parameters: workflow.parameters };
}

/**
 * A node's ui as far as undo goes. How far its parameters are opened
 * (paramsExpanded) is a view of the node, stored with it but not an edit, so
 * opening or closing them is no step of its own.
 */
function editedUi(ui: Workflow['nodes'][number]['ui']): unknown {
  if (!ui) return undefined;
  const { paramsExpanded: _view, ...edited } = ui;
  return Object.keys(edited).length > 0 ? edited : undefined;
}

function signature(value: WorkflowHistorySnapshot): string {
  return JSON.stringify([
    value.nodes.map(node => [node.id, node.type, node.position, node.params, editedUi(node.ui)]),
    value.edges.map(edge => [edge.from.node, edge.from.output, edge.to.node, edge.to.input]),
    value.parameters ?? [],
  ]);
}

/** The undo steps of one open document. */
export class DocumentHistory {
  /** False once the owner changed, the tab closed or the steps were dropped: nothing may use it any more. */
  valid = true;
  /** The document as last rendered, with every step taken since applied to it. */
  workflow: Workflow;
  /** The content is being replaced from outside (a newer revision is loaded): the next render records it as a step. */
  replaced = false;
  private snapshots: WorkflowHistorySnapshot[];
  private index = 0;
  private pending: Partial<Workflow> = {};
  private depth = 0;
  // The signature of the step the history stands on, the one every new step
  // is compared with. A signature is as long as the graph, so no other step
  // keeps one: 50 steps in each of 20 documents would hold a thousand.
  private tip: { step: WorkflowHistorySnapshot; signature: string } | null = null;

  constructor(workflow: Workflow) {
    this.workflow = workflow;
    this.snapshots = [snapshot(workflow)];
  }

  get hasPending(): boolean {
    return Object.keys(this.pending).length > 0;
  }

  /** Whether `next` holds the graph of `step`, the step the history stands on. `next` is that step from here on if it does not. */
  private sameGraph(step: WorkflowHistorySnapshot, next: WorkflowHistorySnapshot): boolean {
    // A change of the camera alone hands back the same arrays.
    if (step.nodes === next.nodes && step.edges === next.edges && step.parameters === next.parameters) return true;
    const known = this.tip?.step === step ? this.tip.signature : signature(step);
    const candidate = signature(next);
    const same = known === candidate;
    this.tip = same ? { step, signature: known } : { step: next, signature: candidate };
    return same;
  }

  /** A change handed up by the canvas; it becomes a step with the next push. */
  queue(patch: Partial<Workflow>, viewport: ViewportReader): void {
    // Seed from the loaded graph immediately before its first edit, rather
    // than an earlier same-ID bootstrap placeholder. Viewport alone adds no step.
    if (this.snapshots.length === 1 && this.index === 0 && !this.hasPending) {
      this.snapshots[0] = { ...snapshot(this.workflow), viewport: viewport() };
    }
    this.pending = { ...this.pending, ...patch };
  }

  /** Makes the queued changes one step. Does nothing while a group is open. */
  push(viewport: ViewportReader): void {
    if (this.depth > 0 || !this.hasPending) return;
    const nextWorkflow = { ...this.workflow, ...this.pending };
    this.pending = {};
    this.workflow = nextWorkflow;
    const next = { ...snapshot(nextWorkflow), viewport: viewport() };
    const tip = this.snapshots[this.index];
    if (tip && this.sameGraph(tip, next)) {
      // The step takes what the comparison leaves out (the camera, how far a
      // node is opened), so a later undo comes back to the document as it was
      // left, not as it was when the step was made.
      const kept = { ...next, viewport: next.viewport ?? tip.viewport };
      if (this.tip?.step === tip) this.tip.step = kept;
      this.snapshots[this.index] = kept;
      return;
    }
    this.append(next);
  }

  private append(step: WorkflowHistorySnapshot): void {
    this.snapshots = this.snapshots.slice(0, this.index + 1);
    this.snapshots.push(step);
    if (this.snapshots.length > MAX_SNAPSHOTS) this.snapshots.shift();
    this.index = this.snapshots.length - 1;
  }

  /**
   * Opens a group: everything queued until the matching end is one step. An
   * edit still waiting for its own step gets it first. Groups nest.
   */
  begin(viewport: ViewportReader): void {
    if (this.depth === 0) this.push(viewport);
    this.depth += 1;
  }

  end(viewport: ViewportReader): void {
    if (this.depth === 0) return;
    this.depth -= 1;
    this.push(viewport);
  }

  /** Closes any open group and makes what is queued a step: before a move through the steps, and when the tab is left. */
  settle(viewport: ViewportReader): void {
    this.depth = 0;
    this.push(viewport);
  }

  /** The document as the canvas should show it: the step it stands on, with anything queued on top. */
  latest(): WorkflowHistorySnapshot {
    return this.hasPending ? snapshot({ ...this.workflow, ...this.pending }) : this.snapshots[this.index];
  }

  /**
   * Takes in content that did not come through this history: what changed
   * while the document was away (a build that went on filling it), or a newer
   * revision that replaced it. It becomes a step of its own, so the next undo
   * does not take it along with the user's own edit. Content that only grew
   * while away becomes the first step when there is nothing to go back to;
   * content that was replaced always leaves what it replaced one undo away.
   */
  resume(workflow: Workflow): void {
    const replaced = this.replaced;
    this.replaced = false;
    this.workflow = workflow;
    if (this.hasPending) return;
    const shown = snapshot(workflow);
    if (this.sameGraph(this.snapshots[this.index], shown)) return;
    if (this.snapshots.length === 1 && !replaced) {
      this.snapshots[0] = shown;
      return;
    }
    this.append(shown);
  }

  /**
   * Takes in content that reached the document on screen without this history:
   * a collaborator's edit through the room, or any other change that was not
   * one of the person's own steps. It becomes a step of its own, so the next
   * undo takes back only the person's own edit. An edit still waiting for its
   * step gets it first. A document that has no step to go back to takes it as
   * its first step. While a group is open the change joins the group.
   */
  takeOutside(workflow: Workflow, viewport: ViewportReader): void {
    if (this.depth > 0) return;
    const shown = snapshot(workflow);
    const known = this.latest();
    if (known.nodes === shown.nodes && known.edges === shown.edges && known.parameters === shown.parameters) return;
    const knownSignature = this.tip?.step === known ? this.tip.signature : signature(known);
    const shownSignature = signature(shown);
    if (knownSignature === shownSignature) {
      // The same graph in other arrays (a node opened further, which is no
      // step): the step it stands on takes them, so the next render compares
      // arrays again instead of the whole graph.
      if (!this.hasPending) {
        const kept = { ...shown, viewport: known.viewport };
        this.snapshots[this.index] = kept;
        this.tip = { step: kept, signature: shownSignature };
      }
      return;
    }
    this.push(viewport);
    this.workflow = workflow;
    if (this.sameGraph(this.snapshots[this.index], shown)) return;
    if (this.snapshots.length === 1) {
      this.snapshots[0] = shown;
      return;
    }
    this.append({ ...shown, viewport: viewport() });
  }

  /**
   * The document is about to be replaced from outside. What it holds becomes
   * the step the history stands on: what was queued, and also content that
   * reached the document without a canvas edit (an applied assistant change,
   * a template or an import loaded into the tab), which no step holds yet.
   * `held` is the document itself when it is not the one on screen, whose last
   * render may be older than what it holds.
   */
  keepBeforeReplace(viewport: ViewportReader, held?: Workflow): void {
    if (held) this.workflow = held;
    this.settle(viewport);
    const shown = { ...snapshot(this.workflow), viewport: viewport() };
    if (!this.sameGraph(this.snapshots[this.index], shown)) this.append(shown);
    this.replaced = true;
  }

  /** A step back exists, or an edit is queued that the move settles into one. */
  get canUndo(): boolean {
    return this.hasPending || this.index > 0;
  }

  /** A step forward exists. An edit still queued would cut it off, so it counts as none. */
  get canRedo(): boolean {
    return !this.hasPending && this.index < this.snapshots.length - 1;
  }

  /** One step back or forward; null at either end. */
  move(direction: -1 | 1, viewport: ViewportReader): WorkflowHistorySnapshot | null {
    // Undo immediately after an edit must work before the 350 ms debounce.
    this.settle(viewport);
    const index = this.index + direction;
    if (index < 0 || index >= this.snapshots.length) return null;
    // A discrete insert may fit the canvas after its graph commit. Preserve
    // that revealed view (and later manual pans) when leaving this entry.
    const view = viewport();
    if (view) this.snapshots[this.index].viewport = { ...view };
    this.index = index;
    const value = this.snapshots[index];
    this.pending = {};
    this.workflow = { ...this.workflow, ...value };
    return value;
  }

  invalidate(): void {
    this.valid = false;
    this.pending = {};
    this.tip = null;
    this.snapshots = [];
    this.index = -1;
    this.depth = 0;
  }
}

function isViewport(value: unknown): value is DocumentViewport {
  const view = value as Partial<DocumentViewport> | null;
  return Boolean(view) && [view!.x, view!.y, view!.scale].every(Number.isFinite);
}

export class WorkflowDocuments {
  private baselines = new Map<string, DocumentBaseline>();
  private statuses = new Map<string, SaveStatus>();
  private localStatus: SaveStatus = 'saved';
  private localSavedAt: number | undefined;
  private sharedId: string | null = null;
  private roomFed = new Set<string>();
  // Draft ids whose row was created, to the row's id, oldest first; read from
  // storage when first needed. The key is the storage scope's: none outside
  // any account, where they are kept for this page only.
  private renamed: Map<string, string> | null = null;
  private renamesKey: string | null = RENAMES_STORE_KEY;
  // Least recently opened first.
  private histories = new Map<string, DocumentHistory>();
  private historyOwner: unknown;
  private active: { history: DocumentHistory; viewport: ViewportReader } | null = null;
  private viewports: Map<string, DocumentViewport> | null = null;
  private version = 0;
  private statusVersion = 0;
  private readonly listeners = new Set<() => void>();
  private readonly statusListeners = new Set<() => void>();
  private readonly flushers = new Set<() => void>();
  private readonly leaveListeners = new Set<() => void>();

  /** A new editor starts with no documents. */
  reset(): void {
    for (const history of this.histories.values()) history.invalidate();
    this.histories.clear();
    this.historyOwner = undefined;
    this.active = null;
    this.baselines.clear();
    this.statuses.clear();
    this.localStatus = 'saved';
    this.localSavedAt = undefined;
    this.sharedId = null;
    this.roomFed.clear();
    this.renamed = null;
    this.viewports = null;
    this.changed();
    this.statusChanged();
  }

  private changed(): void {
    this.version += 1;
    for (const listener of this.listeners) listener();
  }

  private statusChanged(): void {
    this.statusVersion += 1;
    for (const listener of this.statusListeners) listener();
  }

  /** Tells when the saved state of a document changed: what decides whether a tab has unsaved changes. */
  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => { this.listeners.delete(listener); };
  };

  getVersion = (): number => this.version;

  /** Tells when a save status changed. Kept apart from the saved state: a status changes with every save. */
  subscribeStatus = (listener: () => void): (() => void) => {
    this.statusListeners.add(listener);
    return () => { this.statusListeners.delete(listener); };
  };

  /** Changes with every save status, the time of the last local write included. */
  getStatusVersion = (): number => this.statusVersion;

  // --- Saved state ---------------------------------------------------------

  savedKey(id: string): string | undefined {
    return this.baselines.get(id)?.savedKey;
  }

  /** The revision of the cloud row this tab last read or wrote. */
  updatedAt(id: string): string | undefined {
    return this.baselines.get(id)?.updatedAt;
  }

  /**
   * Someone else saved a newer revision of the row: this tab's saves are held
   * back until it loads that revision. For a local tab: another window of the
   * editor stored a newer version of the workflow, which this one does not
   * write over.
   */
  isConflicted(id: string): boolean {
    return this.baselines.get(id)?.conflict === true;
  }

  /**
   * The content with this key is what is stored (loaded, imported, opened,
   * saved to the cloud, exported). `updatedAt` is the row revision that goes
   * with it; a save that reports none leaves none to check the next one against.
   * It ends a conflict: the tab is at a revision of its row again.
   */
  markSaved(id: string, savedKey: string, updatedAt?: string): void {
    const previous = this.baselines.get(id);
    if (previous && previous.savedKey === savedKey && previous.updatedAt === updatedAt && !previous.conflict) return;
    this.baselines.set(id, { savedKey, updatedAt, conflict: false });
    this.changed();
  }

  /**
   * The document that is being edited live with other people, if any: its
   * room is connected and someone else is in it. Everyone there saves the
   * same merged content to the same row, so a save of theirs is not a
   * conflict. The tab keeps its revision and any conflict it is in.
   */
  setShared(id: string | null): void {
    this.sharedId = id;
    if (id) this.roomFed.add(id);
  }

  isShared(id: string): boolean {
    return this.sharedId === id;
  }

  shared(): string | null {
    return this.sharedId;
  }

  /** The tab took content from its room: what it holds is no longer only what this editor made of its row. */
  noteRoomContent(id: string): void {
    this.roomFed.add(id);
  }

  /**
   * Whether the tab was in a live room, or took content from one, since its
   * revision was last settled. A save of the row by someone in that room may
   * have moved the revision without the tab hearing of it.
   */
  isRoomFed(id: string): boolean {
    return this.roomFed.has(id);
  }

  settleRoom(id: string): void {
    this.roomFed.delete(id);
  }

  /**
   * The row is at this revision and the tab's saves name it from here on. A
   * row that only moved still holds what the tab saved. `savedKey` is given
   * when it holds something else that the tab's next save may replace: that
   * is the saved state then, so a tab is never taken for saved at a revision
   * that holds other content. A tab in conflict keeps the revision it was
   * refused at. The saved state says that it was read, not saved (`rebased`),
   * until a save or a load of the tab is confirmed.
   */
  rebase(id: string, updatedAt: string, savedKey?: string): void {
    const previous = this.baselines.get(id);
    if (!previous || previous.conflict) return;
    const next: DocumentBaseline = { ...previous, updatedAt, savedKey: savedKey ?? previous.savedKey, rebased: true };
    if (next.updatedAt === previous.updatedAt && next.savedKey === previous.savedKey) return;
    this.baselines.set(id, next);
    this.changed();
  }

  setConflicted(id: string): void {
    const previous = this.baselines.get(id);
    if (previous?.conflict) return;
    this.baselines.set(id, { ...previous, conflict: true });
    this.changed();
  }

  baseline(id: string): DocumentBaseline | undefined {
    const baseline = this.baselines.get(id);
    return baseline && { ...baseline };
  }

  restoreBaseline(id: string, baseline: DocumentBaseline): void {
    this.baselines.set(id, { ...baseline });
    this.changed();
  }

  // --- Save status ---------------------------------------------------------

  /** The status of one tab's cloud save; undefined hands the tab back to the status of the local save. */
  setSaveStatus(id: string, status: SaveStatus | undefined): void {
    if (this.statuses.get(id) === status) return;
    if (status === undefined) this.statuses.delete(id);
    else this.statuses.set(id, status);
    this.statusChanged();
  }

  /**
   * Local workflows are written to this browser together, so they share one
   * status. `savedAt` is when they were last written (or, at start, when the
   * stored record was).
   */
  setLocalSaveStatus(status: SaveStatus, savedAt?: number): void {
    const at = savedAt ?? this.localSavedAt;
    if (this.localStatus === status && this.localSavedAt === at) return;
    this.localStatus = status;
    this.localSavedAt = at;
    this.statusChanged();
  }

  /** The status of the local save, which every local tab shares. */
  localSaveStatus(): SaveStatus {
    return this.localStatus;
  }

  saveStatus(id: string): SaveStatus {
    return this.statuses.get(id) ?? this.localStatus;
  }

  /**
   * When what the tab holds was last stored: the revision time of its cloud
   * row, or the last write of the local workflows. Undefined when unknown.
   */
  savedAt(id: string): number | undefined {
    const revision = this.baselines.get(id)?.updatedAt;
    if (revision) {
      const time = Date.parse(revision);
      return Number.isFinite(time) ? time : undefined;
    }
    return this.statuses.has(id) ? undefined : this.localSavedAt;
  }

  // --- Lifetime ------------------------------------------------------------

  /** A draft's row was created: the tab goes on under the row's id with its undo steps and its camera. */
  rename(from: string, to: string): void {
    if (from === to) return;
    const renamed = this.storedRenames();
    renamed.delete(from);
    renamed.set(from, to);
    for (const oldest of renamed.keys()) {
      if (renamed.size <= MAX_RENAMES) break;
      renamed.delete(oldest);
    }
    try {
      if (this.renamesKey) localStorage.setItem(this.renamesKey, JSON.stringify([...renamed]));
    } catch { /* followed for this page only */ }
    const history = this.histories.get(from);
    if (history) {
      this.histories.delete(from);
      this.histories.set(to, history);
    }
    const baseline = this.baselines.get(from);
    if (baseline) {
      this.baselines.delete(from);
      this.baselines.set(to, baseline);
    }
    if (this.roomFed.delete(from)) this.roomFed.add(to);
    foreignContent.rename(from, to);
    const status = this.statuses.get(from);
    if (status) {
      this.statuses.delete(from);
      this.statuses.set(to, status);
      this.statusChanged();
    }
    const viewports = this.storedViewports();
    const viewport = viewports.get(from);
    if (viewport) {
      viewports.delete(from);
      this.setViewport(to, viewport);
    }
    this.changed();
  }

  /**
   * The id the document that had `id` goes by now: a draft that got its row
   * since is the row. What refers to a tab by its id (an assistant's
   * proposal) still finds it after that, also after a reload.
   */
  currentId(id: string): string {
    let current = id;
    const renamed = this.storedRenames();
    for (let hops = 0; hops < MAX_RENAMES && renamed.has(current); hops += 1) current = renamed.get(current)!;
    return current;
  }

  /**
   * Whose drafts are renamed from here on: the renames are read from, and
   * written to, that storage scope's record. The record written before it
   * was kept per account holds drafts that got rows, which only an account's
   * drafts do: the first account to read it takes it over.
   */
  setStorageScope(scope: BrowserStorageScope): void {
    const key = browserStorageKey(RENAMES_STORE_KEY, scope);
    if (key === this.renamesKey) return;
    this.renamesKey = key;
    this.renamed = null;
  }

  private storedRenames(): Map<string, string> {
    if (this.renamed) return this.renamed;
    const renamed = new Map<string, string>();
    const key = this.renamesKey;
    try {
      if (key && key !== browserStorageKey(RENAMES_STORE_KEY, LOCAL_BROWSER_STORAGE_SCOPE) && localStorage.getItem(key) === null) {
        const unscoped = localStorage.getItem(RENAMES_STORE_KEY);
        if (unscoped !== null) {
          localStorage.setItem(key, unscoped);
          localStorage.removeItem(RENAMES_STORE_KEY);
        }
      }
    } catch { /* the earlier record stays where it is */ }
    try {
      const parsed: unknown = JSON.parse((key && localStorage.getItem(key)) || '[]');
      if (Array.isArray(parsed)) {
        for (const pair of parsed) {
          if (Array.isArray(pair) && typeof pair[0] === 'string' && typeof pair[1] === 'string') renamed.set(pair[0], pair[1]);
        }
      }
    } catch { /* an unreadable record names no draft */ }
    this.renamed = renamed;
    return renamed;
  }

  /** Forgets every document that is no longer open in a tab. */
  retain(openIds: ReadonlySet<string>): void {
    let dropped = false;
    for (const [id, history] of this.histories) {
      if (openIds.has(id)) continue;
      history.invalidate();
      this.histories.delete(id);
    }
    for (const id of this.baselines.keys()) {
      if (!openIds.has(id)) dropped = this.baselines.delete(id) || dropped;
    }
    for (const id of this.statuses.keys()) {
      if (!openIds.has(id)) this.statuses.delete(id);
    }
    for (const id of this.roomFed) {
      if (!openIds.has(id)) this.roomFed.delete(id);
    }
    if (dropped) this.changed();
  }

  // --- Undo history --------------------------------------------------------

  /**
   * The undo steps of a document, kept while its tab is open. They belong to
   * one owner: a new owner invalidates every history, so nothing recorded for
   * one account can be replayed into another. At most 20 documents keep their
   * steps; the one opened longest ago loses them first.
   */
  historyFor(owner: unknown, id: string, workflow: Workflow): DocumentHistory {
    if (this.historyOwner !== owner) {
      for (const history of this.histories.values()) history.invalidate();
      this.histories.clear();
      this.historyOwner = owner;
    }
    let history = this.histories.get(id);
    if (history) this.histories.delete(id);
    else history = new DocumentHistory(workflow);
    this.histories.set(id, history);
    for (const [oldestId, oldest] of this.histories) {
      if (this.histories.size <= MAX_HISTORIES) break;
      oldest.invalidate();
      this.histories.delete(oldestId);
    }
    return history;
  }

  /**
   * The tab's content is about to be replaced from outside the canvas: by a
   * newer revision of its row, or by an assistant's proposal that is applied.
   * What the tab holds becomes a step, whatever put it there, and the new
   * content becomes the next one, so an undo goes back to exactly what was
   * there. `held` is the tab's workflow, for a tab that is not on screen.
   */
  contentReplaced(id: string, held?: Workflow): void {
    const history = this.histories.get(id);
    if (!history?.valid) return;
    const onScreen = this.active?.history === history;
    history.keepBeforeReplace(onScreen ? this.active!.viewport : () => undefined, onScreen ? undefined : held);
  }

  /** The history that begin and end act on: the open tab's. */
  setActiveHistory(history: DocumentHistory | null, viewport: ViewportReader = () => undefined): void {
    this.active = history && { history, viewport };
  }

  /** Brackets the open tab's next changes into one undo step. */
  readonly history = {
    begin: (): void => {
      if (this.active?.history.valid) this.active.history.begin(this.active.viewport);
    },
    end: (): void => {
      if (this.active?.history.valid) this.active.history.end(this.active.viewport);
    },
  };

  // --- Camera --------------------------------------------------------------

  private storedViewports(): Map<string, DocumentViewport> {
    if (this.viewports) return this.viewports;
    const viewports = new Map<string, DocumentViewport>();
    try {
      const parsed: unknown = JSON.parse(localStorage.getItem(VIEWPORT_STORE_KEY) || '{}');
      if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
        for (const [id, value] of Object.entries(parsed)) {
          if (isViewport(value)) viewports.set(id, { x: value.x, y: value.y, scale: value.scale });
        }
      }
    } catch { /* an unreadable record means no remembered cameras */ }
    this.viewports = viewports;
    return viewports;
  }

  /** Where the tab's canvas was left, also before the last reload. */
  viewport(id: string): DocumentViewport | null {
    return this.storedViewports().get(id) ?? null;
  }

  setViewport(id: string, viewport: DocumentViewport): void {
    const viewports = this.storedViewports();
    viewports.delete(id);
    viewports.set(id, viewport);
    // The record outlives the tab, so a workflow opened again gets its camera
    // back; the workflows left longest ago drop out.
    for (const oldest of viewports.keys()) {
      if (viewports.size <= MAX_VIEWPORTS) break;
      viewports.delete(oldest);
    }
    try {
      localStorage.setItem(VIEWPORT_STORE_KEY, JSON.stringify(Object.fromEntries(viewports)));
    } catch { /* the camera is then remembered for this page only */ }
  }

  // --- Coordination --------------------------------------------------------

  /** Registers a save that is written later (the debounced local save), so it can be forced out. */
  onFlush(flusher: () => void): () => void {
    this.flushers.add(flusher);
    return () => { this.flushers.delete(flusher); };
  }

  /** Writes a pending local save now: before the page goes away, or before something reads what is stored. */
  flush(): void {
    for (const flusher of this.flushers) flusher();
  }

  /** Registers work that must reach a document before another one takes its place on the canvas. */
  onBeforeLeave(listener: () => void): () => void {
    this.leaveListeners.add(listener);
    return () => { this.leaveListeners.delete(listener); };
  }

  /** The open tab is about to change, and the canvas still shows the document being left. */
  announceLeave(): void {
    for (const listener of this.leaveListeners) listener();
  }
}

/** The documents of the editor on this page. */
export const workflowDocuments = new WorkflowDocuments();

/** A tab's save status, re-rendering the reader when it changes. */
export function useSaveStatus(id: string, documents: WorkflowDocuments = workflowDocuments): SaveStatus {
  return useSyncExternalStore(documents.subscribeStatus, () => documents.saveStatus(id));
}
