// What a tab and its room do with each other the first time the room's content
// has arrived. It is decided once, from facts about which side is newer, and
// never before the room has been seen: a tab written into a room unseen is a
// write concurrent with everything the room holds.
//
// The outcomes:
//   bind   both hold the same; nothing is written either way
//   push   the tab is newer: the room takes it (only the entries that differ)
//   adopt  the room is newer: the tab takes it
//   merge  both moved on from a state they shared: the tab's changes since
//          then are applied onto the room's
//   ask    nothing says which is newer: the person is asked (see RoomQuestion)

import { stableJson } from '../features/workflow/cloudSaveQueue';
import type { Workflow, WorkflowEdge, WorkflowNode } from '../types';
import {
  comparedEntry, edgeKey, serializeParameters, storedEntries, type RoomContent, type RoomStamp,
} from './yjsDoc';

/**
 * Who a participant is to a room.
 * - cloudMember: a member of the team that owns the workflow; the tab is the
 *   workflow's saved row.
 * - cloudGuest: someone let in by a share link; the tab holds the workflow as
 *   the invitation handed it over.
 * - localHost: on the app's own backend, whoever's workflow it is: the room
 *   was created from this tab, or the session came to this tab of theirs.
 * - localGuest: on the app's own backend, someone who joined through a link.
 */
export type RoomRole = 'cloudMember' | 'cloudGuest' | 'localHost' | 'localGuest';

export type FirstSyncOutcome = 'bind' | 'push' | 'adopt' | 'merge' | 'askSaved' | 'askSession';

export interface FirstSyncFacts {
  role: RoomRole;
  /** A viewer cannot change the room. */
  canWrite: boolean;
  /** Other people in the room now. Unknown counts as someone. */
  others: number;
  roomEmpty: boolean;
  /** roomContentId of the room and of the tab. */
  roomContent: string;
  tabContent: string;
  /** The tab holds no nodes, links, frames, comments or parameters. */
  tabBlank: boolean;
  /**
   * The tab holds work of this person that the room cannot have: unsaved
   * against its row (a team member), or made since the tab last held what the
   * room held (everyone else). True when that cannot be told.
   */
  tabChanged: boolean;
  /** The state the tab's changes were made from is known, so they can be applied onto the room. */
  hasBase: boolean;
  /** What the room says it was last saved as. */
  stamp: RoomStamp | null;
  /** The revision of the row the tab was loaded from or last saved to (a team member). */
  tabRevision: string | undefined;
}

/**
 * The decision, by role.
 *
 * Everyone: an empty room takes the tab; equal content binds; a viewer takes
 * the room; an empty tab never replaces a room.
 *
 * A team member compares the room's stamp with the tab's row revision:
 * - the room is a saved revision older than the tab's: the row moved on
 *   without the room (a session that ended, work saved since), the room takes
 *   the tab;
 * - the room is at the tab's revision or a later one: the room is newer;
 * - the room holds edits that were never saved, on top of a revision older
 *   than the tab's: with others in it the live session wins, with nobody in
 *   it the person is asked;
 * - no stamp (a room written by an editor that sets none): with others in it
 *   the room is live and wins, with nobody in it it is abandoned and the row
 *   wins.
 * "The room is newer" means: a tab without work of its own takes the room, a
 * tab with unsaved work has that work applied onto the room.
 *
 * A guest of a cloud room has no row. A room that is exactly a saved revision,
 * with nobody in it, and differs from what the invitation just handed over is
 * older than the row: it takes the tab. Any other room is taken.
 *
 * On the app's own backend there are no revisions. A tab that still holds what
 * it held when it last matched the room takes the room. A tab changed since:
 * the host's own replaces a room nobody is in; otherwise the person is asked.
 */
export function decideFirstSync(facts: FirstSyncFacts): FirstSyncOutcome {
  if (facts.roomEmpty) return facts.tabBlank || !facts.canWrite ? 'bind' : 'push';
  if (facts.roomContent === facts.tabContent) return 'bind';
  if (!facts.canWrite) return 'adopt';
  const takeRoom = (): FirstSyncOutcome => (!facts.tabChanged ? 'adopt' : facts.hasBase ? 'merge' : 'askSession');
  switch (facts.role) {
    case 'cloudMember': {
      const stamp = facts.tabRevision === undefined ? null : facts.stamp;
      if (!stamp) {
        if (facts.others > 0) return takeRoom();
        return facts.tabBlank ? 'adopt' : 'push';
      }
      if (Date.parse(stamp.revision) >= Date.parse(facts.tabRevision as string)) return takeRoom();
      if (stamp.content === facts.roomContent) return facts.tabBlank ? 'askSaved' : 'push';
      return facts.others > 0 ? takeRoom() : 'askSaved';
    }
    case 'cloudGuest':
      if (facts.others === 0 && facts.stamp?.content === facts.roomContent && !facts.tabBlank) return 'push';
      return facts.tabBlank ? 'adopt' : takeRoom();
    case 'localHost':
    case 'localGuest':
      if (facts.tabBlank || !facts.tabChanged) return 'adopt';
      if (facts.hasBase) return 'merge';
      return facts.role === 'localHost' && facts.others === 0 ? 'push' : 'askSession';
  }
}

/**
 * What the person is asked when nothing says which side is newer.
 * - saved: the room holds changes that were never saved, the workflow was
 *   saved elsewhere since, and nobody is in the room.
 * - session: the tab was changed outside the room, and the room may be in use.
 * - overlap: the same entries were changed here and in the room.
 */
export type RoomQuestion =
  | { kind: 'saved'; workflowName: string }
  | { kind: 'session'; workflowName: string }
  | { kind: 'overlap'; workflowName: string; count: number };

/**
 * The answer.
 * - mine: the tab's version goes into the room.
 * - theirs: the tab takes the room's version (asked 'session': what the tab
 *   held stays as a copy in a tab of its own).
 * - both: asked 'saved' only; the room's version opens as a workflow of its
 *   own and the room takes the tab's.
 * - null: the question was closed. Nothing changes, and it is asked again
 *   when the tab comes back on screen.
 */
export type RoomAnswer = 'mine' | 'theirs' | 'both' | null;

type Kind = 'nodes' | 'edges' | 'groups' | 'comments';
type Item = Workflow[Kind] extends Array<infer T> | undefined ? T : never;

/** The entries of one kind by the key a room stores them under, each with the text it is compared by. */
function entriesOf(kind: Kind, content: RoomContent): Map<string, { item: unknown; text: string }> {
  const items = (content[kind] ?? []) as unknown[];
  const keys = kind === 'edges'
    ? items.map(item => edgeKey(item as WorkflowEdge))
    : items.map(item => (item as { id?: string } | null)?.id ?? '');
  const stored = new Map(storedEntries({ nodes: [], edges: [], groups: [], comments: [], [kind]: items })[kind]);
  const entries = new Map<string, { item: unknown; text: string }>();
  keys.forEach((key, index) => {
    if (!stored.has(key)) return;
    const text = comparedEntry(kind, stored.get(key));
    if (text !== null) entries.set(key, { item: items[index], text });
  });
  return entries;
}

export interface MergedRoom {
  /** What both the tab and the room hold from here on. */
  merged: RoomContent;
  /** Entries (and the name, and the parameters) that were changed on both sides, differently. */
  overlaps: number;
}

/**
 * Applies what `mine` changed since `base` onto `theirs`. An entry only one
 * side changed takes that side's value (a deletion included); an entry both
 * changed to the same value has it; an entry both changed differently is an
 * overlap and takes the side `prefer` names.
 */
export function mergeRoomContent(
  base: RoomContent, mine: RoomContent, theirs: RoomContent, prefer: 'mine' | 'theirs' = 'mine',
): MergedRoom {
  let overlaps = 0;
  /** Which side's value stands for one thing, given each side's text for it (undefined: it has none). */
  const side = (b: string | undefined, m: string | undefined, t: string | undefined): 'mine' | 'theirs' => {
    if (m === t || t === b) return 'mine';
    if (m === b) return 'theirs';
    overlaps += 1;
    return prefer;
  };

  const mergeKind = <K extends Kind>(kind: K): Item[] => {
    const before = entriesOf(kind, base);
    const here = entriesOf(kind, mine);
    const there = entriesOf(kind, theirs);
    const merged: Item[] = [];
    for (const key of new Set([...here.keys(), ...there.keys()])) {
      const from = side(before.get(key)?.text, here.get(key)?.text, there.get(key)?.text);
      const entry = (from === 'mine' ? here : there).get(key);
      if (!entry) continue;
      const own = here.get(key)?.item as WorkflowNode | undefined;
      // The catalogue entry of a node is never stored in a room: this editor's stays.
      merged.push((kind === 'nodes' && from === 'theirs' && own?.node_info
        ? { ...(entry.item as WorkflowNode), node_info: own.node_info } : entry.item) as Item);
    }
    return merged;
  };

  const nodes = mergeKind('nodes') as WorkflowNode[];
  const nodeIds = new Set(nodes.map(node => node.id));
  // A link to a node the other side deleted has nothing to hold on to.
  const edges = (mergeKind('edges') as WorkflowEdge[]).filter(edge => nodeIds.has(edge.from.node) && nodeIds.has(edge.to.node));
  const groups = mergeKind('groups') as RoomContent['groups'];
  const comments = mergeKind('comments') as NonNullable<RoomContent['comments']>;
  const name = side(base.name, mine.name, theirs.name) === 'mine' ? mine.name : theirs.name;
  const listText = (content: RoomContent) => stableJson(serializeParameters(content.parameters));
  const parameters = side(listText(base), listText(mine), listText(theirs)) === 'mine' ? mine.parameters : theirs.parameters;
  return { merged: { name, nodes, edges, groups, comments, parameters }, overlaps };
}
