import type * as Y from 'yjs';
import type { RoomSync } from './roomSync';

/** A room's document and what binds it to its tab. */
export interface RoomDoc {
  doc: Y.Doc;
  sync: RoomSync | null;
}

/** How many workflows this editor remembers the last room content of. */
const MAX_MATCHED = 200;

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
  // (roomContentId), oldest first. It outlives the document: the next session
  // reads from it whether the tab was changed since.
  private matched = new Map<string, string>();

  /** Whose documents these are. Another person starts with none. */
  setOwner(owner: string | null): void {
    if (owner === this.owner) return;
    this.dropAll();
    this.matched.clear();
    this.owner = owner;
  }

  get(workflowId: string | null | undefined): RoomDoc | undefined {
    return workflowId ? this.docs.get(workflowId) : undefined;
  }

  /** The kept document of the workflow's room, or a new one. */
  open(workflowId: string, create: () => Y.Doc): Y.Doc {
    return this.entry(workflowId, create).doc;
  }

  /** The kept entry of the workflow's room, made with `create` when there is none. */
  entry(workflowId: string, create: () => Y.Doc): RoomDoc {
    let entry = this.docs.get(workflowId);
    if (!entry) {
      entry = { doc: create(), sync: null };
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

  matchedContent
(workflowId: string): string | undefined {
    return this.matched.get(workflowId);
  }

  /** The tab left its room holding this content; null when it may hold more than the room got. */
  noteMatched(workflowId: string, content: string | null): void {
    this.matched.delete(workflowId);
    if (content === null) return;
    this.matched.set(workflowId, content);
    for (const oldest of this.matched.keys()) {
      if (this.matched.size <= MAX_MATCHED) break;
      this.matched.delete(oldest);
    }
  }
}
