// Which open workflows hold content that was not made in this editor, and
// whether the queue modes ("On change", "Instant") may run a tab by
// themselves.
//
// A queue mode runs what this person made. Content from elsewhere marks its
// tab: a collaborator's or a guest's edit that the room applied, the content
// of a room just joined, an assistant's draft the person applied, a version of
// the shared workflow restored, a workflow opened from a file, the Files panel
// or a share address (the editor cannot tell whether the person wrote it), the
// workflow of a run on this computer (a guest, the assistant or a trigger may
// have started it). A template that ships with the app does not. A queue mode does not run a
// marked tab until the person has pressed Run for it, so that nobody can make
// this computer run a step by typing it into a shared workflow or by sending a
// file, and a draft does not run before the person has looked at it. A tab
// bound to a room pauses the queue modes for as long as it is bound, whatever
// it holds: anyone in the room may change it at any moment.
//
// Only a press that runs the whole workflow (Run, Run on Cloud, a sample
// sheet) clears the mark, and only of what the tab held when the press began:
// Run selected runs a part of it. The marks are kept in this browser by
// workflow id, so the tabs a reload restores and a closed tab reopened keep
// theirs.
//
// The windows of a local editor share that list as they share their stored
// workflows, so a mark speaks of what the window that made it holds. A window
// learns of the others' marks from the storage event, and reads the list again
// when content another window stored comes into a tab of its own (opened): that
// content brings its mark along. A Run pressed here ends the stored mark only
// when what ran here is what the mark speaks of; the mark of a version only
// another window holds waits in the list for whoever opens that version.

import { getDefaultStore, useAtomValue } from 'jotai';
import { useSyncExternalStore } from 'react';
import { isFlagOn } from '../../components/canvas/model/nodeFlags';
import { collabRoomIdAtom } from '../../state/collabSession';
import type { Workflow, WorkflowEdge, WorkflowNode } from '../../types';
import { isDrawingOnly } from '../../utils/drawingOnly';
import { getInnerWorkflow } from '../../utils/subgraphView';

export const FOREIGN_CONTENT_KEY = 'bionodulo.runs.foreignContent.v1';

/** Marks kept in this browser; the oldest is forgotten first. */
export const FOREIGN_CONTENT_LIMIT = 500;

/**
 * The two ends of each link of a level. A link that comes from outside can be
 * damaged (no `from`, no `to`), and this is read while a room's content
 * arrives, where a throw would lose the whole change: such a link is read as
 * what it holds, so it still counts in the key and never goes unnoticed.
 */
function linksOf(edges: readonly WorkflowEdge[]): unknown[] {
  return edges.map(edge => [edge?.from?.node, edge?.from?.output, edge?.to?.node, edge?.to?.input]);
}

/**
 * A step with its values and flags, or null for a node that is no step. A node
 * that only draws counts by its flags alone, and only while one is on: a muted
 * reroute stops the steps that read through it, while its place, a note's text
 * or a frame's title run nothing.
 */
function stepOf(node: WorkflowNode): unknown[] | null {
  const muted = isFlagOn(node, 'muted');
  const bypassed = isFlagOn(node, 'bypassed');
  if (!isDrawingOnly(node)) return [node.id, node.type, runParams(node), muted, bypassed];
  if (muted || bypassed) return [node.id, node.type, null, muted, bypassed];
  return null;
}

function stepsOf(nodes: readonly WorkflowNode[]): unknown[] {
  return nodes.map(stepOf).filter(step => step !== null);
}

/** A node's values as a run reads them: a subgraph's own workflow by what it runs, at every level. */
function runParams(node: WorkflowNode): unknown {
  const inner = node.type === 'subgraph' ? getInnerWorkflow(node) : null;
  if (!inner) return node.params;
  const stored = node.params.workflow as Record<string, unknown>;
  return { ...node.params, workflow: { ...stored, nodes: stepsOf(inner.nodes), edges: linksOf(inner.edges) } };
}

/** Writes an object's keys in one order: a room hands values back in its own. */
const inKeyOrder = (_key: string, value: unknown) => (value && typeof value === 'object' && !Array.isArray(value)
  ? Object.fromEntries(Object.entries(value).sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0)))
  : value);

// What each node object and each link list gave a content key. An edit makes
// a new node object (and a new list when the links change), never changes one
// in place, so the key of an edited workflow writes the edited node again and
// reads the others from here: a keystroke costs one node, not the graph.
const writtenSteps = new WeakMap<WorkflowNode, string>();
const writtenLinks = new WeakMap<readonly WorkflowEdge[], string>();

function writtenStep(node: WorkflowNode): string {
  let written = writtenSteps.get(node);
  if (written === undefined) {
    const step = stepOf(node);
    written = step === null ? '' : JSON.stringify(step, inKeyOrder);
    writtenSteps.set(node, written);
  }
  return written;
}

/**
 * What a run of the workflow is made of: its steps with their values, whether
 * each is muted or bypassed (a reroute, note or frame too), and the links
 * between them. A note's text, a frame's title and the place of a node are
 * not part of it. Two keys are equal exactly when that is the same.
 */
export function runContentKey(workflow: Pick<Workflow, 'id' | 'nodes' | 'edges'>): string {
  let links = writtenLinks.get(workflow.edges);
  if (links === undefined) {
    links = JSON.stringify(linksOf(workflow.edges));
    writtenLinks.set(workflow.edges, links);
  }
  const steps = workflow.nodes.map(writtenStep).filter(Boolean).join(',');
  return `${JSON.stringify(workflow.id ?? null)}|[${steps}]|${links}`;
}

function readStored(): string[] {
  try {
    const parsed: unknown = JSON.parse(localStorage.getItem(FOREIGN_CONTENT_KEY) ?? '[]');
    return Array.isArray(parsed) ? parsed.filter((id): id is string => typeof id === 'string' && id.length > 0) : [];
  } catch {
    return [];
  }
}

const without = (ids: string[], id: string) => ids.filter(candidate => candidate !== id);

class ForeignContent {
  /** Marked workflow ids, each with the moment it was marked in this page (0: before it loaded). */
  private marks = new Map<string, number>();
  /** The stored list as this page last read or wrote it. */
  private stored: ReadonlySet<string> = new Set();
  /** Ids whose stored mark speaks of another window's version, not of what this page holds. */
  private elsewhere = new Set<string>();
  /** Ids marked for content this page has not stored yet: no other window can have run that. */
  private unstored = new Set<string>();
  private clock = 0;
  private listeners = new Set<() => void>();

  constructor() {
    this.reload();
    // Another window of the editor changed the list.
    if (typeof window !== 'undefined') {
      window.addEventListener('storage', event => {
        if (event.key === FOREIGN_CONTENT_KEY || event.key === null) this.sync();
      });
    }
  }

  private changed(): void {
    for (const listener of this.listeners) listener();
  }

  /**
   * Applies one change to what this browser keeps. Another page of the editor
   * keeps its marks in the same list, so the list is read again rather than
   * overwritten with this page's view of it.
   */
  private keep(change: (ids: string[]) => string[]): void {
    try {
      const next = change(readStored()).slice(-FOREIGN_CONTENT_LIMIT);
      localStorage.setItem(FOREIGN_CONTENT_KEY, JSON.stringify(next));
      this.stored = new Set(next);
    } catch {
      /* storage blocked or full: the marks stay in memory for this page */
    }
  }

  /** Holds `id` as marked now, and forgets the oldest marks over the limit. */
  private hold(id: string): void {
    this.clock += 1;
    this.marks.delete(id);
    this.marks.set(id, this.clock);
    for (const oldest of this.marks.keys()) {
      if (this.marks.size <= FOREIGN_CONTENT_LIMIT) break;
      this.marks.delete(oldest);
    }
  }

  /** Reads the marks this browser keeps, as the editor does when it starts. */
  reload(): void {
    this.stored = new Set(readStored());
    this.marks = new Map([...this.stored].map(id => [id, 0]));
    this.elsewhere.clear();
    this.unstored.clear();
    this.changed();
  }

  /**
   * Takes on the marks other windows stored since. One that is new here counts
   * from now, so a press that began before it does not clear it. A mark this
   * page holds stays when the list lost it: a Run pressed in another window ran
   * what that window held. One this page's own Run passed over is not new.
   */
  sync(): void {
    this.stored = new Set(readStored());
    for (const id of this.elsewhere) {
      if (!this.stored.has(id) && !this.marks.has(id)) this.elsewhere.delete(id);
    }
    let added = false;
    for (const id of this.stored) {
      if (this.marks.has(id) || this.elsewhere.has(id)) continue;
      this.elsewhere.add(id);
      this.hold(id);
      added = true;
    }
    if (added) this.changed();
  }

  /** Tab `to` gets what another window, or a closed tab, kept as `from`: a mark of that comes with it. */
  opened(from: string, to = from): void {
    this.sync();
    if (this.stored.has(from)) this.mark(to);
    else this.copy(from, to);
    if (from === to) this.unstored.delete(to);
  }

  /**
   * This page is about to store these tabs. A mark made for what they hold
   * must be on the list by then: a Run pressed in another window since took it
   * off, for the version that window held.
   */
  storing(ids: readonly string[]): void {
    const marked = ids.filter(id => this.unstored.has(id));
    if (marked.length === 0) return;
    const listed = readStored();
    const lost = marked.filter(id => !listed.includes(id));
    if (lost.length > 0) this.keep(kept => [...kept, ...lost]);
  }

  /** This page has stored these tabs. */
  storedNow(ids: readonly string[]): void {
    for (const id of ids) this.unstored.delete(id);
  }

  has(id: string | null | undefined): boolean {
    return Boolean(id) && this.marks.has(id as string);
  }

  /** The tab took content that was not made here. */
  mark(id: string): void {
    if (!id) return;
    const known = this.marks.has(id);
    this.hold(id);
    this.elsewhere.delete(id);
    this.unstored.add(id);
    // Marked again (a room hands a tab every keystroke of a participant): only
    // the moment is new, and a press that began before it no longer clears it.
    // The list is written only when a Run in another window took the id out.
    if (known && this.stored.has(id)) return;
    this.keep(ids => [...without(ids, id), id]);
    if (!known) this.changed();
  }

  /** The moment now, for a press to clear later only the marks it saw. */
  stamp(): number {
    return this.clock;
  }

  /**
   * The person ran the tab's content. With `seenAt` (a stamp taken when the
   * press began) a mark made after that stays: content that arrived while the
   * press was on its way was not what the person ran. `overtaken`: another
   * window stored a newer version than the one that ran, and the stored mark
   * stays for that version.
   */
  clear(id: string, seenAt = Number.POSITIVE_INFINITY, overtaken = false): void {
    const markedAt = this.marks.get(id);
    if (markedAt === undefined || markedAt > seenAt) return;
    this.marks.delete(id);
    this.unstored.delete(id);
    if (overtaken) this.elsewhere.add(id);
    if (!this.elsewhere.has(id)) this.keep(ids => without(ids, id));
    this.changed();
  }

  /**
   * The tab goes on under another id (a draft that got its row, a room
   * joined): its mark goes with it. A mark that speaks of another window's
   * version is not the tab's: it stays on the list, for that version.
   */
  rename(from: string, to: string): void {
    if (from === to || !this.marks.has(from)) return;
    const markedAt = this.marks.get(from) as number;
    this.marks.delete(from);
    if (!this.elsewhere.has(from)) {
      this.marks.set(to, markedAt);
      if (this.unstored.delete(from)) this.unstored.add(to);
      this.keep(ids => [...without(without(ids, from), to), to]);
    }
    this.changed();
  }

  /** `to` holds a copy of what `from` holds here (a duplicate, "Keep mine as a copy"). */
  copy(from: string, to: string): void {
    if (from !== to && this.marks.has(from) && !this.elsewhere.has(from)) this.mark(to);
  }

  subscribe(listener: () => void): () => void {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }
}

export const foreignContent = new ForeignContent();

/**
 * `handed` takes the place of what the tab held, and this editor did not make
 * it (a room, the assistant): the tab is marked when a run of it would now do
 * something else than before. A tab that is marked already is marked again
 * without comparing (a room hands a tab every move of a participant): a press
 * that began before it does not clear the mark.
 */
export function noteForeignContent(
  held: Pick<Workflow, 'id' | 'nodes' | 'edges'> | null | undefined,
  handed: Pick<Workflow, 'id' | 'nodes' | 'edges'>,
): void {
  if (!handed.id) return;
  if (!foreignContent.has(handed.id) && held && runContentKey(held) === runContentKey(handed)) return;
  foreignContent.mark(handed.id);
}

const subscribeMarks = (listener: () => void) => foreignContent.subscribe(listener);

/** Why the queue modes do not run a tab by themselves: it is bound to a room, or it holds content from elsewhere. */
export type QueuePause = 'room' | 'foreign';

/** Whether, and why, a queue mode may not run the workflow `workflowId` by itself now. */
export function queuePauseOf(workflowId: string | null | undefined): QueuePause | null {
  if (!workflowId) return null;
  if (getDefaultStore().get(collabRoomIdAtom) === workflowId) return 'room';
  return foreignContent.has(workflowId) ? 'foreign' : null;
}

/** queuePauseOf for the shell, rendered again when it changes. */
export function useQueuePause(workflowId: string | null | undefined): QueuePause | null {
  const roomId = useAtomValue(collabRoomIdAtom);
  const marked = useSyncExternalStore(subscribeMarks, () => foreignContent.has(workflowId));
  if (!workflowId) return null;
  if (roomId === workflowId) return 'room';
  return marked ? 'foreign' : null;
}
