// What a tab and its room do with each other the first time the room's content
// has arrived. It is decided once, from facts about which side is newer, and
// never before the room has been seen: a tab written into a room unseen is a
// write concurrent with everything the room holds.
//
// The outcomes:
//   wait   the room is empty and someone who may be filling it is there: it is
//          given a moment, and then decided anew
//   bind   both hold the same; nothing is written either way
//   push   the tab is newer: the room takes it (only the entries that differ)
//   adopt  the room is newer: the tab takes it
//   adoptKeepMine  the same, and what the tab held stays as a copy
//   merge  both moved on from a state they shared: the tab's changes since
//          then are applied onto the room's
//   ask    nothing says which is newer: the person is asked (see RoomQuestion)

import { newestOf } from '../features/workflow/newest';
import { stableJson } from '../features/workflow/openWorkflow';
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

export type FirstSyncOutcome = 'wait' | 'bind' | 'push' | 'adopt' | 'adoptKeepMine' | 'merge' | 'askSaved' | 'askSession';

export interface FirstSyncFacts {
  role: RoomRole;
  /** A viewer cannot change the room. */
  canWrite: boolean;
  /** Other people in the room now. Unknown counts as someone. */
  others: number;
  roomEmpty: boolean;
  /** This tab has given whoever is in the empty room time to fill it. */
  waited: boolean;
  /** roomContentId of the room and of the tab. */
  roomContent: string;
  tabContent: string;
  /**
   * The room holds something else than this tab did when it was last in it.
   * False also when this editor remembers nothing of that.
   */
  roomChanged: boolean;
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
  /**
   * The revision of the saved workflow this tab's content is: the row it was
   * loaded from or last saved to (a team member), or the one the invitation
   * handed it over as (a cloud guest, at the opening that followed the join).
   * Undefined where nothing says, which is every tab on the app's own backend,
   * a guest whose website named no revision, and a guest who comes back after
   * a pause.
   */
  tabRevision: string | undefined;
}

/**
 * The decision, by role.
 *
 * Everyone: equal content binds; a viewer takes the room and writes nothing;
 * an empty tab never replaces a room. A viewer cannot be asked which version
 * goes on, since the room refuses theirs. On the app's own backend somebody
 * can be made a viewer while they work, so changes of their own are kept as a
 * copy there.
 *
 * That someone else is in a room says the room is in use. It does not say the
 * room is newer than a tab: a guest who reopened last week's link is in last
 * week's room. So presence never decides which side wins, only whether a tab
 * may be written into the room without a question.
 *
 * A team member compares the room's stamp with the tab's row revision
 * (newestOf, the one rule for which of a room and a row is newer):
 * 1. the stamp is at the tab's revision or a later one: the room is that
 *    revision plus what was done since, the newer side. A tab without work of
 *    its own takes the room, a tab with unsaved work has that work applied
 *    onto the room;
 * 2. the stamp is older and the room holds exactly the stamped content: the
 *    row moved on without the room (a session that ended, work saved since).
 *    The room takes the tab;
 * 3. anything else (no stamp, or edits that were never saved on top of an
 *    older revision): nothing shows the room to be newer than the row. With
 *    others in the room the person is asked, whether the tab holds unsaved
 *    work or not: taking the room would put content of unknown age over the
 *    row, and applying the tab's unsaved work onto it would too, entry by
 *    entry, since that work was made from the row. With nobody in the room an
 *    unstamped room is abandoned and the row wins, and a stamped one asks.
 *
 * A guest of a cloud room has no row of their own, but the invitation named the
 * revision of the saved workflow it handed over, so the same rule decides
 * (newestOf): a room that is exactly a saved revision older than that one, with
 * nobody in it, is the older side and takes the tab. Any other room is taken,
 * and so is an emptied room that was saved after the invitation. Where no
 * revision was named - a website from before it said, or a guest who comes back
 * after a pause, whose tab is of unknown age - nothing shows the room to be the
 * older side, and the guest takes every room that holds something.
 *
 * On the app's own backend there are no revisions. A tab that still holds what
 * it held when it last matched the room takes the room. A tab changed since:
 * the host's own replaces a room nobody is in, when the room is as this tab
 * left it or this editor never shared it; otherwise the person is asked.
 *
 * An empty room is filled by the tab only when nobody else is in it. With
 * someone in it, it is being filled by them or was emptied by them: a tab
 * written into it would be a write concurrent with theirs, entry against
 * entry, and emptying a tab that holds work because someone is there would
 * take presence for newer the other way round. So they get a moment first, and
 * what they put in is then judged like any room with content. When nothing
 * comes, a guest whose tab holds nothing of their own takes the empty room and
 * everyone else is asked. A team member reads the stamp first, as in a room
 * with content: a room that was emptied and saved at the tab's revision or
 * later is the newer side.
 */
export function decideFirstSync(facts: FirstSyncFacts): FirstSyncOutcome {
  const takeRoom = (): FirstSyncOutcome => (!facts.tabChanged ? 'adopt' : facts.hasBase ? 'merge' : 'askSession');
  const cloud = facts.role === 'cloudMember' || facts.role === 'cloudGuest';
  // Which of the room and the tab's own saved revision is the newer side. On
  // the app's own backend there are no revisions, so nothing says.
  const newest = cloud ? newestOf(facts.tabRevision, facts.stamp, facts.roomContent) : 'unknown';
  // The stamp of a room a team member can compare with a row.
  const stamp = facts.role === 'cloudMember' && facts.tabRevision !== undefined ? facts.stamp : null;
  if (facts.roomEmpty) {
    if (facts.tabBlank || !facts.canWrite) return 'bind';
    if (newest === 'room') return takeRoom();
    // A guest against a room that was emptied and saved as it is: only a tab
    // the invitation named a newer revision for goes into it. A room nobody
    // can name a save of (no stamp, or markRoomUnsaved) is filled as before.
    if (facts.role === 'cloudGuest' && facts.stamp?.content === facts.roomContent && newest !== 'row') return takeRoom();
    if (facts.others === 0) return 'push';
    if (!facts.waited) return 'wait';
    const guest = facts.role === 'cloudGuest' || facts.role === 'localGuest';
    return guest && !facts.tabChanged ? 'adopt' : 'askSession';
  }
  if (facts.roomContent === facts.tabContent) return 'bind';
  if (!facts.canWrite) return facts.role === 'localGuest' && !facts.tabBlank && facts.tabChanged ? 'adoptKeepMine' : 'adopt';
  switch (facts.role) {
    case 'cloudMember':
      if (newest === 'room') return takeRoom();
      if (newest === 'row') return facts.tabBlank ? 'askSaved' : 'push';
      if (facts.others > 0) return facts.tabBlank ? takeRoom() : 'askSession';
      if (stamp) return 'askSaved';
      return facts.tabBlank ? 'adopt' : 'push';
    case 'cloudGuest':
      if (facts.others === 0 && newest === 'row' && !facts.tabBlank) return 'push';
      return facts.tabBlank ? 'adopt' : takeRoom();
    case 'localHost':
    case 'localGuest':
      if (facts.tabBlank || !facts.tabChanged) return 'adopt';
      if (facts.hasBase) return 'merge';
      return facts.role === 'localHost' && facts.others === 0 && !facts.roomChanged ? 'push' : 'askSession';
  }
}

/**
 * What the person is asked when nothing says which side is newer.
 * - saved: the room holds changes that were never saved, the workflow was
 *   saved elsewhere since, and nobody is in the room.
 * - session: the tab holds work the room is not known to hold (changed
 *   outside the room, or saved since the room was last known to be saved),
 *   and the room may be in use.
 * - overlap: the same entries were changed here and in the room.
 */
export type RoomQuestion =
  | { kind: 'saved'; workflowName: string }
  | { kind: 'session'; workflowName: string }
  | { kind: 'overlap'; workflowName: string };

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

type Kind = 'nodes' | 'edges' | 'comments';
type Item = Workflow[Kind] extends Array<infer T> | undefined ? T : never;

/** The entries of one kind by the key a room stores them under, each with the text it is compared by. */
function entriesOf(kind: Kind, content: RoomContent): Map<string, { item: unknown; text: string }> {
  const items = (content[kind] ?? []) as unknown[];
  const keys = kind === 'edges'
    ? items.map(item => edgeKey(item as WorkflowEdge))
    : items.map(item => (item as { id?: string } | null)?.id ?? '');
  const stored = new Map(storedEntries({ nodes: [], edges: [], comments: [], [kind]: items })[kind]);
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
  const comments = mergeKind('comments') as NonNullable<RoomContent['comments']>;
  const name = side(base.name, mine.name, theirs.name) === 'mine' ? mine.name : theirs.name;
  const listText = (content: RoomContent) => stableJson(serializeParameters(content.parameters));
  const parameters = side(listText(base), listText(mine), listText(theirs)) === 'mine' ? mine.parameters : theirs.parameters;
  return { merged: { name, nodes, edges, comments, parameters }, overlaps };
}
