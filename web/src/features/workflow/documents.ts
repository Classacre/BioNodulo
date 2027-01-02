// What every open workflow tab keeps besides its content: the undo steps, the
// state it was last saved in, the revision of its cloud row and the camera it
// was left at. A tab keeps all of it while it is open, so switching tabs loses
// nothing, and the unsaved mark belongs to the tab that was edited.

import { useSyncExternalStore } from 'react';
import type { Workflow } from '../../types';
import { browserStorageKey, LOCAL_BROWSER_STORAGE_SCOPE, type BrowserStorageScope } from '../../utils/browserStorageScope';
import { foreignContent } from '../runs/foreignContent';
import { TakenByOthers } from './takenByOthers';

export type DocumentViewport = { x: number; y: number; scale: number };

/** What an undo step holds of a workflow. */
export type Graph = Pick<Workflow, 'nodes' | 'edges' | 'parameters'>;

/** What an undo or a redo shows: the graph, and the camera it was left at. */
export type WorkflowHistorySnapshot = Graph & { viewport?: DocumentViewport };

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

const MAX_STEPS = 49;
const MAX_HISTORIES = 20;
const MAX_VIEWPORTS = 200;
const MAX_RENAMES = 200;
const VIEWPORT_STORE_KEY = 'bionodulo.viewport.byWorkflow';
// What refers to a tab by its id outlives a reload (an assistant's proposal is
// kept with its chat), so the ids drafts had before they got their rows are
// kept in this browser too, for each account apart (browserStorageKey); the
// local editor's under the key itself.
const RENAMES_STORE_KEY = 'bionodulo.workflow.renamedDrafts';

const NO_GRAPH: Graph = { nodes: [], edges: [], parameters: [] };

function graphOf(workflow: Workflow): Graph {
  return { nodes: workflow.nodes, edges: workflow.edges, parameters: workflow.parameters };
}

export function sameLists(a: Graph, b: Graph): boolean {
  return a.nodes === b.nodes && a.edges === b.edges && a.parameters === b.parameters;
}

/**
 * A node's ui as far as undo goes. How far its parameters are opened
 * (paramsExpanded) is a view of the node, stored with it but not an edit, so
 * opening or closing them is no step of its own.
 */
export function editedUi(ui: Workflow['nodes'][number]['ui']): Workflow['nodes'][number]['ui'] {
  if (!ui) return undefined;
  const { paramsExpanded: _view, ...edited } = ui;
  return Object.keys(edited).length > 0 ? edited : undefined;
}

function signature(value: Graph): string {
  return JSON.stringify([
    value.nodes.map(node => [node.id, node.type, node.position, node.params, editedUi(node.ui)]),
    value.edges.map(edge => [edge.from.node, edge.from.output, edge.to.node, edge.to.input]),
    value.parameters ?? [],
  ]);
}

/**
 * One change of the person's: the graph it was made from and the graph it
 * made. The two are the arrays the tab held, so a step costs two references,
 * and they differ only in what the person did.
 */
interface Step {
  before: Graph;
  after: Graph;
  /** Not this person's: the tab took over what was saved elsewhere. */
  elsewhere?: true;
}

/** What a live room did to one document, for its undo history (roomSteps.ts). */
export interface RoomChanges {
  /** The room changed the document from `before` to `after`: what differs between the two is not this person's. */
  note: (before: Workflow, after: Workflow) => void;
  /** Whether the room did any of what differs between `known`, what the history knows of, and `shown`. */
  has: (known: Graph, shown: Graph) => boolean;
  /**
   * `current` with what the room changed between `known` and `shown`, and
   * whether that was `all` that differs; null when it did none of it. `shown`
   * counts as drawn from here on.
   */
  follow: (known: Graph, shown: Graph, current: Graph) => { graph: Graph; all: boolean } | null;
  /** `shown` is drawn: what the room did in it is no longer new. */
  drawn: (shown: Graph) => void;
  /** Takes the step between `from` and `to` in the document as it is `now`; `left` counts what stays because someone else changed it since. */
  applyStep: (from: Graph, to: Graph, now: Graph) => { graph: Graph; left: number };
}

/** Set by the collaboration unit, which loads what follows a room; before that no document has one. */
export const roomSteps: { track: (() => RoomChanges) | null } = { track: null };

/**
 * The rule for which of a room and a saved row is newer (newest.ts), there
 * once the collaboration unit is loaded. Before that no tab was ever in a
 * room, and no row is a room's save.
 */
export const roomRule: {
  current: Pick<typeof import('./newest'), 'newestOf' | 'stampedAt' | 'tabHoldsRow'> | null;
} = { current: null };

/**
 * The undo steps of one open document. A step goes from one graph to another.
 * In a document its room has changed a step is taken back entry by entry in
 * the document as it is by then, and what the room put into the document is
 * never a step: undo takes back what this person did, not what others did.
 */
export class DocumentHistory {
  /** False once the owner changed, the tab closed or the steps were dropped: nothing may use it any more. */
  valid = true;
  /** The document as last rendered, with every step taken since applied to it. */
  workflow: Workflow;
  /** The content is being replaced from outside (a newer revision is loaded): the next render records it as a step. */
  replaced = false;
  /** That content was saved elsewhere, and the person did nothing to get it. */
  private fromElsewhere = false;
  private steps: Step[] = [];
  /** How many of the steps are done: the last of them is undone next, the one after them redone. */
  private index = 0;
  /** The camera before the first step and after each one, as it was left. */
  private cameras: Array<DocumentViewport | undefined> = [undefined];
  /** The graph the history stands on: what the document holds without an edit that waits for its step. */
  private current: Graph;
  private pending: Partial<Workflow> = {};
  private depth = 0;
  // The signature of the graph the history stands on, the one every new step
  // is compared with. A signature is as long as the graph, so no other graph
  // keeps one: 50 graphs in each of 20 documents would hold a thousand.
  private tip: { graph: Graph; signature: string } | null = null;
  /** What the document's room did to it; null while no room has changed it. */
  private room: RoomChanges | null = null;

  constructor(workflow: Workflow) {
    this.workflow = workflow;
    this.current = graphOf(workflow);
  }

  get hasPending(): boolean {
    return Object.keys(this.pending).length > 0;
  }

  /** Whether `next` holds what the history stands on; the signature kept is that of `next` from here on. */
  private sameGraph(next: Graph): boolean {
    // A change of the camera alone hands back the same arrays.
    if (sameLists(this.current, next)) return true;
    const known = this.tip?.graph === this.current ? this.tip.signature : signature(this.current);
    const candidate = signature(next);
    this.tip = { graph: next, signature: candidate };
    return known === candidate;
  }

  /**
   * The graph the history stands on, in the arrays the document holds now:
   * they differ in what a comparison leaves out (how far a node is opened). A
   * step that ends or begins at it takes them too, so an undo comes back to
   * the document as it was left, not as it was when the step was made.
   */
  private standOn(graph: Graph): void {
    const done = this.steps[this.index - 1];
    const next = this.steps[this.index];
    if (done?.after === this.current) done.after = graph;
    if (next?.before === this.current) next.before = graph;
    if (this.tip?.graph === this.current) this.tip.graph = graph;
    this.current = graph;
  }

  /** A change handed up by the canvas; it becomes a step with the next push. */
  queue(patch: Partial<Workflow>, viewport: ViewportReader): void {
    // Seed from the loaded graph immediately before its first edit, rather
    // than an earlier same-ID bootstrap placeholder. Viewport alone adds no step.
    if (this.steps.length === 0 && !this.hasPending) {
      this.current = graphOf(this.workflow);
      this.cameras = [viewport()];
    }
    this.pending = { ...this.pending, ...patch };
  }

  /** Makes the queued changes one step. Does nothing while a group is open. */
  push(viewport: ViewportReader): void {
    if (this.depth > 0 || !this.hasPending) return;
    this.workflow = { ...this.workflow, ...this.pending };
    this.pending = {};
    const next = graphOf(this.workflow);
    const camera = viewport();
    if (!this.sameGraph(next)) {
      this.append(next, camera);
      return;
    }
    this.standOn(next);
    this.cameras[this.index] = camera ?? this.cameras[this.index];
  }

  private append(after: Graph, camera?: DocumentViewport): void {
    this.steps = [...this.steps.slice(0, this.index), { before: this.current, after }];
    this.cameras = [...this.cameras.slice(0, this.index + 1), camera];
    if (this.steps.length > MAX_STEPS) {
      this.steps.shift();
      this.cameras.shift();
    }
    this.index = this.steps.length;
    this.current = after;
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

  /** The document as the canvas should show it: the graph it stands on, with anything queued on top. */
  latest(): WorkflowHistorySnapshot {
    return this.hasPending ? graphOf({ ...this.workflow, ...this.pending }) : { ...this.current, viewport: this.cameras[this.index] };
  }

  /** The document's room changed it from `before` to `after`. */
  noteRoomChange(before: Workflow, after: Workflow): void {
    this.room ??= roomSteps.track?.() ?? null;
    this.room?.note(before, after);
  }

  /**
   * Moves the graph the history stands on along with what the room changed
   * between `known` and `shown`, without a step. In a group that is open the
   * step it becomes starts from there, so that step never holds an entry only
   * the room changed. Answers whether that was all that differs.
   */
  private followRoom(known: Graph, shown: Graph): boolean {
    const followed = this.room?.follow(known, shown, this.current);
    if (!followed) return false;
    this.current = followed.all && !this.hasPending ? shown : followed.graph;
    return followed.all;
  }

  /**
   * Takes in content that did not come through this history: what changed
   * while the document was away (a build that went on filling it), or a newer
   * revision that replaced it. It becomes a step of its own, so the next undo
   * does not take it along with the user's own edit. Content that only grew
   * while away becomes the first step when there is nothing to go back to;
   * content that was replaced always leaves what it replaced one undo away.
   * What a tab takes from the room it joins is not replaced content: the
   * history follows it like any change of the room. Only an empty room that
   * nobody ever filled is taken as a step (see RoomSync.replaceTab).
   */
  resume(workflow: Workflow): void {
    const { replaced, fromElsewhere } = this;
    this.replaced = false;
    this.fromElsewhere = false;
    this.workflow = workflow;
    if (this.hasPending) return;
    const shown = graphOf(workflow);
    if (replaced) this.room?.drawn(shown);
    else if (this.followRoom(this.current, shown)) return;
    if (fromElsewhere) this.takeElsewhere(shown);
    else this.takeStep(shown, undefined, replaced);
  }

  /**
   * What was saved elsewhere is one step together with what was taken over
   * right before it, so a colleague who saves often pushes none of this
   * person's steps out. What the person had undone stays within reach of Undo,
   * as they did nothing that would cut it off: going back was a step, too.
   */
  private takeElsewhere(shown: Graph): void {
    if (this.sameGraph(shown)) {
      this.standOn(shown);
      return;
    }
    const last = this.steps[this.index - 1];
    const undone = this.steps.slice(this.index);
    if (last?.elsewhere && undone.length === 0) {
      last.after = shown;
      this.current = shown;
      return;
    }
    if (undone.length > 0) {
      const here = this.current;
      const camera = this.cameras[this.index];
      this.index = this.steps.length;
      this.current = undone[undone.length - 1].after;
      this.append(here, camera);
    }
    this.append(shown);
    this.steps[this.index - 1].elsewhere = true;
  }

  /**
   * What the document holds by now, without an edit that waits, is a step of
   * its own when it differs; where there is no step to go back to it is what
   * the document starts from, unless `always`.
   */
  private takeStep(shown: Graph, camera: DocumentViewport | undefined, always = false): void {
    if (this.sameGraph(shown)) this.standOn(shown);
    else if (this.steps.length > 0 || always) this.append(shown, camera);
    else {
      this.current = shown;
      this.cameras = [undefined];
    }
  }

  /**
   * Takes in content that reached the document on screen without this
   * history. What the room changed is no step: the history goes along with
   * it. Any other change (a node dialog's, an MCP edit) becomes a step of its
   * own, so the next undo does not take it along with the person's own edit.
   * An edit still waiting for its step gets it first. A document that has no
   * step to go back to takes the content as where it starts. While a group is
   * open, a change that is not the room's joins the group.
   */
  takeOutside(workflow: Workflow, viewport: ViewportReader): void {
    const shown = graphOf(workflow);
    const known = this.latest();
    if (sameLists(known, shown)) return;
    if (this.depth > 0) {
      this.followRoom(known, shown);
      // What the group did so far is in the document that shows this.
      for (const field of Object.keys(this.pending) as Array<keyof Workflow>) {
        (this.pending as Record<string, unknown>)[field] = workflow[field];
      }
      return;
    }
    if (!this.room?.has(known, shown)) {
      const knownSignature = !this.hasPending && this.tip?.graph === this.current ? this.tip.signature : signature(known);
      const shownSignature = signature(shown);
      if (knownSignature === shownSignature) {
        // The same graph in other arrays (a node opened further, which is no
        // step): the history takes them, so the next render compares arrays
        // again instead of the whole graph.
        if (!this.hasPending) {
          this.standOn(shown);
          this.tip = { graph: shown, signature: shownSignature };
        }
        return;
      }
    }
    this.push(viewport);
    if (this.followRoom(this.current, shown)) return;
    this.workflow = workflow;
    this.takeStep(shown, viewport());
  }

  /**
   * The document is about to be replaced from outside. What it holds becomes
   * the step the history stands on: what was queued, and also content that
   * reached the document without a canvas edit (an applied assistant change,
   * a template or an import loaded into the tab), which no step holds yet.
   * `held` is the document itself when it is not the one on screen, whose last
   * render may be older than what it holds.
   */
  keepBeforeReplace(viewport: ViewportReader, held?: Workflow, elsewhere = false): void {
    if (held) this.workflow = held;
    this.settle(viewport);
    const shown = graphOf(this.workflow);
    if (!this.followRoom(this.current, shown)) this.takeStep(shown, viewport(), true);
    this.replaced = true;
    this.fromElsewhere = elsewhere;
  }

  /** A step back exists, or an edit is queued that the move settles into one. */
  get canUndo(): boolean {
    return this.hasPending || this.index > 0;
  }

  /** A step forward exists. An edit still queued would cut it off, so it counts as none. */
  get canRedo(): boolean {
    return !this.hasPending && this.index < this.steps.length;
  }

  /**
   * One step back or forward, taken in the document as it is now; null at
   * either end. `left`: how much of the step stays as it is because someone
   * else changed it since. `elsewhere`: this took back what was not the person's.
   */
  move(direction: -1 | 1, viewport: ViewportReader): (WorkflowHistorySnapshot & { left: number; elsewhere: boolean }) | null {
    // Undo immediately after an edit must work before the 350 ms debounce.
    this.settle(viewport);
    const step = this.steps[direction < 0 ? this.index - 1 : this.index];
    if (!step) return null;
    // A discrete insert may fit the canvas after its graph commit. Preserve
    // that revealed view (and later manual pans) when leaving this entry.
    const view = viewport();
    if (view) this.cameras[this.index] = { ...view };
    this.index += direction;
    const [from, to] = direction < 0 ? [step.after, step.before] : [step.before, step.after];
    const { graph, left } = this.room?.applyStep(from, to, graphOf(this.workflow)) ?? { graph: to, left: 0 };
    this.current = graph;
    this.workflow = { ...this.workflow, ...graph };
    return { ...graph, viewport: this.cameras[this.index], left, elsewhere: direction < 0 && step.elsewhere === true };
  }

  invalidate(): void {
    this.valid = false;
    this.pending = {};
    this.tip = null;
    this.steps = [];
    this.cameras = [];
    this.current = NO_GRAPH;
    this.index = 0;
    this.depth = 0;
    this.room = null;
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
  /** What others in a session took out of the tabs and no save has gone by without yet. */
  readonly takenByOthers = new TakenByOthers();
  // Per tab, the revision its room's stamp named when the tab last saw it.
  private roomStamps = new Map<string, string>();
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
  private readonly apartListeners = new Set<(id: string) => void>();
  private readonly leaveListeners = new Set<() => void>();
  private readonly roomTakenListeners = new Set<(id: string, revision: string) => void>();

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
    this.roomStamps.clear();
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
    if (previous && previous.savedKey === savedKey && previous.updatedAt === updatedAt && !previous.conflict && !previous.rebased) return;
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

  /**
   * The tab's room changed it from `before` to `after`: its undo history goes
   * along with that without a step, once it is drawn (DocumentHistory). Said
   * from the update of the tab itself, so it is exactly what the room did,
   * whatever else the tab took in since it was last drawn.
   */
  noteRoomChange(id: string, before: Workflow, after: Workflow): void {
    this.histories.get(id)?.noteRoomChange(before, after);
    this.takenByOthers.note(id, before, after);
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
   * What the stamp of the tab's room says, read from the room's document
   * while the tab is bound to it: the revision of the row the room was last
   * saved as, or null for a room without a stamp. Kept after the tab has left
   * its room: a save that is refused later is judged by the last stamp the
   * tab saw.
   */
  noteRoomStamp(id: string, revision: string | null): void {
    if (revision === null) this.roomStamps.delete(id);
    else this.roomStamps.set(id, revision);
  }

  roomStamp(id: string): { revision: string } | null {
    const revision = this.roomStamps.get(id);
    return revision === undefined ? null : { revision };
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
    const stamp = this.roomStamps.get(from);
    if (stamp !== undefined) {
      this.roomStamps.delete(from);
      this.roomStamps.set(to, stamp);
    }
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
    this.takenByOthers.retain(openIds);
    for (const id of this.roomFed) {
      if (!openIds.has(id)) this.roomFed.delete(id);
    }
    for (const id of this.roomStamps.keys()) {
      if (!openIds.has(id)) this.roomStamps.delete(id);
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
   * there. `held` is the tab's workflow, for a tab that is not on screen;
   * `elsewhere` says that the tab takes it over by itself (followSaved.ts).
   */
  contentReplaced(id: string, held?: Workflow, elsewhere = false): void {
    const history = this.histories.get(id);
    if (!history?.valid) return;
    const onScreen = this.active?.history === history;
    history.keepBeforeReplace(onScreen ? this.active!.viewport : () => undefined, onScreen ? undefined : held, elsewhere);
  }

  /**
   * The person changes the open tab by something that is no canvas edit and
   * no replacement either (an assistant's proposal worked into a shared
   * workflow): one undo step that holds this change alone. What the room
   * changes before the tab is drawn again is not part of it, as it would be
   * of a replacement.
   */
  commitChange(id: string, patch: Partial<Graph>): void {
    if (!this.active?.history.valid || this.histories.get(id) !== this.active.history) return;
    const { history, viewport } = this.active;
    history.begin(viewport);
    history.queue(patch, viewport);
    history.end(viewport);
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

  /** Registers a save that can end where it is: see setApart. */
  onSetApart(listener: (id: string) => void): () => void {
    this.apartListeners.add(listener);
    return () => { this.apartListeners.delete(listener); };
  }

  /**
   * What was edited in a workflow so far is saved as it is, and the change that
   * comes next is a save of its own: the audit log tells the assistant's
   * proposal from what the person did before and after it.
   */
  setApart(id: string): void {
    for (const listener of this.apartListeners) listener(id);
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

  /** Registers who wants to know what the room of a bound tab holds (announceRoomTaken). */
  onRoomTaken(listener: (id: string, revision: string) => void): () => void {
    this.roomTakenListeners.add(listener);
    return () => { this.roomTakenListeners.delete(listener); };
  }

  /**
   * The tab is bound to its room, whose stamp names this revision: the tab
   * holds the row as it was saved there, and what was done in the room and
   * here since. Said when the two are bound, when the room's content has
   * arrived again, and when the stamp changes.
   */
  announceRoomTaken(id: string, revision: string): void {
    for (const listener of this.roomTakenListeners) listener(id, revision);
  }
}

/** The documents of the editor on this page. */
export const workflowDocuments = new WorkflowDocuments();

/** A tab's save status, re-rendering the reader when it changes. */
export function useSaveStatus(id: string, documents: WorkflowDocuments = workflowDocuments): SaveStatus {
  return useSyncExternalStore(documents.subscribeStatus, () => documents.saveStatus(id));
}
