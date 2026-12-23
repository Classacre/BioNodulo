import type * as Y from 'yjs';
import { RoomDelivery } from './roomDelivery';
import type { RoomSync } from './roomSync';

/** A room's document, what binds it to its tab, and what the room is known to hold of it. */
export interface RoomDoc {
  doc: Y.Doc;
  sync: RoomSync | null;
  delivery: RoomDelivery;
}

/** How many workflows this editor remembers the last room content of. */
const MAX_MATCHED = 200;

/** Where the last room content of each workflow is kept in this browser. */
export const ROOM_MATCH_KEY = 'bionodulo.collab.roomMatch.v1';

function readMatched(owner: string | null): Map<string, string> {
  try {
    const stored = JSON.parse(localStorage.getItem(ROOM_MATCH_KEY) ?? 'null') as { owner?: unknown; matched?: unknown } | null;
    if (!stored || stored.owner !== owner || !Array.isArray(stored.matched)) return new Map();
    return new Map(stored.matched.filter((entry): entry is [string, string] => (
      Array.isArray(entry) && typeof entry[0] === 'string' && typeof entry[1] === 'string'
    )));
  } catch {
    return new Map();
  }
}

/**
 * The room documents of one person's session, one per workflow whose room was
 * opened, kept for as long as that workflow's tab is open.
 *
 * Only the tab on screen has a connection. Its document is not thrown away
 * when another tab comes on screen or the connection drops: it holds this
 * person's edits, also the ones the room has not received yet, and when the
 * tab is back the connection is attached to the same document, so the two
 * sides exchange what each is missing. A document made anew would have to
 * choose between the tab and the room again, and lose one of them.
 *
 * A document is dropped when its tab closes, when the session ends, when the
 * room refuses the person, and when the person changes: what one person has
 * not sent yet must never go out under another's name.
 *
 * What a session with many tabs keeps: one Yjs document for each tab that was
 * on screen during the session, about as large as that workflow (the largest
 * shipped template, 305 kB as a file, is a document of 110 kB when encoded),
 * and growing little with edits, since a replaced value is collected. Plus
 * one short text per workflow for `matched`.
 */
export class RoomDocs {
  private docs = new Map<string, RoomDoc>();
  private owner: string | null = null;
  // Per workflow, the id of the content its tab and its room last agreed on
  // (roomContentId), oldest first. It outlives the document, and with
  // `remember` the page: a later session reads from it whether the tab was
  // changed since, and a tab that was not is the room's tab still.
  private matched = new Map<string, string>();

  /**
   * `remember`: keep `matched` in this browser, for rooms without revisions
   * (the app's own backend), where nothing else says whether a tab that comes
   * back after a reload still holds what its room held.
   */
  constructor(private readonly remember = false) {}

  /** Whose documents these are. Another person starts with none, and with what this browser remembers for them. */
  setOwner(owner: string | null): void {
    if (owner === this.owner) return;
    this.dropAll();
    this.owner = owner;
    this.matched = this.remember ? readMatched(owner) : new Map();
  }

  get(workflowId: string | null | undefined): RoomDoc | undefined {
    return workflowId ? this.docs.get(workflowId) : undefined;
  }

  /** The kept document of the workflow's room and what goes with it, or a new one, made with `create`. */
  entry(workflowId: string, create: () => Y.Doc): RoomDoc {
    let entry = this.docs.get(workflowId);
    if (!entry) {
      const doc = create();
      entry = { doc, sync: null, delivery: new RoomDelivery(doc) };
      this.docs.set(workflowId, entry);
    }
    return entry;
  }

  drop(workflowId: string): void {
    const entry = this.docs.get(workflowId);
    if (!entry) return;
    this.docs.delete(workflowId);
    entry.sync?.stop();
    entry.doc.destroy();
  }

  dropAll(): void {
    for (const workflowId of Array.from(this.docs.keys())) this.drop(workflowId);
  }

  /** Drops the documents of workflows that are no longer open in a tab. */
  retain(openIds: ReadonlySet<string>): void {
    for (const workflowId of Array.from(this.docs.keys())) {
      if (!openIds.has(workflowId)) this.drop(workflowId);
    }
  }

  /** The workflows whose room document is kept. */
  ids(): string[] {
    return Array.from(this.docs.keys());
  }

  /** The page is going away: what every bound tab and its room agree on now is what a reload finds. */
  rememberAll(): void {
    for (const entry of this.docs.values()) entry.sync?.remember();
  }

  matchedContent(workflowId: string): string | undefined {
    return this.matched.get(workflowId);
  }

  /** The tab left its room holding this content; null when it may hold more than the room got. */
  noteMatched(workflowId: string, content: string | null): void {
    if (this.matched.get(workflowId) === (content ?? undefined)) return;
    this.matched.delete(workflowId);
    if (content !== null) this.matched.set(workflowId, content);
    for (const oldest of this.matched.keys()) {
      if (this.matched.size <= MAX_MATCHED) break;
      this.matched.delete(oldest);
    }
    if (!this.remember) return;
    try {
      localStorage.setItem(ROOM_MATCH_KEY, JSON.stringify({ owner: this.owner, matched: Array.from(this.matched) }));
    } catch {
      /* storage blocked or full: remembered for this page only */
    }
  }
}
