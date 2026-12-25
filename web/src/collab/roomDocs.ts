import type * as Y from 'yjs';
import { RoomDelivery } from './roomDelivery';
import type { RoomSync } from './roomSync';

/**
 * Told what the room is known to hold of one workflow's document: whenever
 * that changes, and once more when the document is thrown away (`dropped`),
 * after which nothing more will ever reach the room.
 */
export type OnDelivery = (workflowId: string, delivery: RoomDelivery, dropped: boolean) => void;

/** A room's document, what binds it to its tab, and what the room is known to hold of it. */
export interface RoomDoc {
  doc: Y.Doc;
  sync: RoomSync | null;
  delivery: RoomDelivery;
}

/** How many workflows this editor remembers the last room content of, confirmed and unconfirmed each. */
const MAX_MATCHED = 200;

/** Where the last room content of each workflow is kept in this browser. */
export const ROOM_MATCH_KEY = 'bionodulo.collab.roomMatch.v1';

/** What is remembered of the rooms of one person: per workflow the id of a content (roomContentId), oldest first. */
interface RoomNotes {
  /** What the tab and its room last agreed on. */
  matched: Map<string, string>;
  /** What the tab held when it left the room, where the room had not confirmed all of it. */
  unconfirmed: Map<string, string>;
}

const noNotes = (): RoomNotes => ({ matched: new Map(), unconfirmed: new Map() });

function notesIn(list: unknown): Map<string, string> {
  if (!Array.isArray(list)) return new Map();
  return new Map(list.filter((entry): entry is [string, string] => (
    Array.isArray(entry) && typeof entry[0] === 'string' && typeof entry[1] === 'string'
  )));
}

/** What this browser holds for `owner`; null when it holds nothing of theirs, or cannot be read. */
function storedNotes(owner: string | null): RoomNotes | null {
  try {
    const stored = JSON.parse(localStorage.getItem(ROOM_MATCH_KEY) ?? 'null') as { [Key in 'owner' | keyof RoomNotes]?: unknown } | null;
    if (!stored || stored.owner !== owner) return null;
    return { matched: notesIn(stored.matched), unconfirmed: notesIn(stored.unconfirmed) };
  } catch {
    return null;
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
 * one short text per workflow for `notes`.
 */
export class RoomDocs {
  private docs = new Map<string, RoomDoc>();
  private owner: string | null = null;
  // What each tab held when it was last in its room, in one of the two lists.
  // It outlives the document, and with `remember` the page: a later session
  // reads from it whether the tab was changed since, and a tab that was not is
  // the room's tab still; and whether the room was, so that nobody's work
  // there is replaced unseen.
  private notes = noNotes();
  /** This browser took the last note. Where it does not, what this page remembers is ahead of what is stored. */
  private storing = true;

  /**
   * `remember`: keep the notes in this browser, for rooms without revisions
   * (the app's own backend), where nothing else says whether a tab that comes
   * back after a reload still holds what its room held. The windows of one
   * person share them.
   */
  constructor(private readonly remember = false, private readonly onDelivery?: OnDelivery) {}

  /** Whose documents these are. Another person starts with none, and with what this browser remembers for them. */
  setOwner(owner: string | null): void {
    if (owner === this.owner) return;
    this.dropAll();
    this.owner = owner;
    this.notes = noNotes();
    this.storing = true;
    this.readNotes();
  }

  get(workflowId: string | null | undefined): RoomDoc | undefined {
    return workflowId ? this.docs.get(workflowId) : undefined;
  }

  /** The kept document of the workflow's room and what goes with it, or a new one, made with `create`. */
  entry(workflowId: string, create: () => Y.Doc): RoomDoc {
    let entry = this.docs.get(workflowId);
    if (!entry) {
      const doc = create();
      const delivery = new RoomDelivery(doc);
      delivery.onChange = () => this.onDelivery?.(workflowId, delivery, false);
      entry = { doc, sync: null, delivery };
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
    // Said once, with the document already gone: nothing of it can reach the room any more.
    entry.delivery.onChange = null;
    entry.delivery.closed();
    this.onDelivery?.(workflowId, entry.delivery, true);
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

  /** Another window of this person may have noted something since. */
  private readNotes(): void {
    if (this.remember && this.storing) this.notes = storedNotes(this.owner) ?? this.notes;
  }

  /** What the tab and its room last agreed on; undefined also when the tab left with something unconfirmed since. */
  matchedContent(workflowId: string): string | undefined {
    this.readNotes();
    return this.notes.matched.get(workflowId);
  }

  /** What the tab held when it left its room, when the room had not confirmed all of it. */
  leftUnconfirmed(workflowId: string): string | undefined {
    this.readNotes();
    return this.notes.unconfirmed.get(workflowId);
  }

  /** The tab is in its room, or left it, holding this content; `confirmed`: the room is known to hold it too. */
  noteMatched(workflowId: string, content: string, confirmed = true): void {
    this.readNotes();
    const { matched, unconfirmed } = this.notes;
    const [list, other] = confirmed ? [matched, unconfirmed] : [unconfirmed, matched];
    if (list.get(workflowId) === content && !other.has(workflowId)) return;
    other.delete(workflowId);
    list.delete(workflowId);
    list.set(workflowId, content);
    for (const oldest of list.keys()) {
      if (list.size <= MAX_MATCHED) break;
      list.delete(oldest);
    }
    if (!this.remember) return;
    try {
      localStorage.setItem(ROOM_MATCH_KEY, JSON.stringify({
        owner: this.owner, matched: Array.from(matched), unconfirmed: Array.from(unconfirmed),
      }));
      this.storing = true;
    } catch {
      // Storage blocked or full: remembered for this page only.
      this.storing = false;
    }
  }
}
