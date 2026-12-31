// Which of a shared room and the saved row of its workflow is the newer one.
//
// Three things hold a workflow that people share: each open tab, the room, and
// the saved row. Whenever one of them is about to replace another, the facts
// that cannot lie decide, and nothing else does:
// - the revision of the saved row, as the website names it;
// - the stamp of the room: the revision a team member's bound tab last saved,
//   and the id of that content. It is written into the same document the
//   saver's edits went into, so whoever holds the stamp holds everything the
//   saver had put into the room before that save.
//
// Asked by: the first sync of a team member (collab/firstSync.ts), the stamp
// a bound tab writes (collab/CollabLayer.tsx), and the save queue for a
// refused save, a refused run, a room that was left and the end of a conflict
// (cloudSaveQueue.ts). This file is loaded with the collaboration unit, so the
// save queue, which the editor starts with, reaches it through `roomRule`.

import { inLinkOrder, linksPerInput } from '../../utils/inputLinks';
import type { Workflow } from '../../types';
import { roomRule } from './documents';
import { stableJson } from '../../utils/stableJson';

/**
 * - room: the stamp is at the row's revision or a later one. The room is that
 *   revision plus what was done since.
 * - row: the stamp is older and the room holds exactly the stamped content.
 *   The row moved on without the room.
 * - unknown: nothing says. Never a reason to replace anything: the person is
 *   asked, a copy is kept, or the save is held as a conflict.
 */
export type Newest = 'room' | 'row' | 'unknown';

/**
 * `roomContent` is the id of what the room holds (roomContentId), given by a
 * caller that has the room's document; without it an older stamp says nothing.
 */
export function newestOf(
  rowRevision: string | undefined,
  stamp: { revision: string; content?: string } | null | undefined,
  roomContent?: string,
): Newest {
  if (!stamp || !rowRevision) return 'unknown';
  const stamped = Date.parse(stamp.revision);
  const saved = Date.parse(rowRevision);
  if (!Number.isFinite(stamped) || !Number.isFinite(saved)) return 'unknown';
  if (stamped >= saved) return 'room';
  return roomContent !== undefined && roomContent === stamp.content ? 'row' : 'unknown';
}

/**
 * Whether a stamp names exactly this revision of the row. Asked about a row
 * that was just read: a stamp is written with the revision of a confirmed
 * save, so such a row cannot be older than a stamp that is true.
 *
 * What a later stamp means depends on when it was seen. One seen BEFORE the
 * row was asked for names no save of that row (a guest with a changed client
 * can write one), and the callers that need that strictness hold only such a
 * stamp against the answer. One that arrived while the answer was on its way
 * can be a save made since; the save queue reads the row once more for it, and
 * `leaveRoom` and `settleWithRoom` take the cautious side instead (the tab
 * stays fed by its room, a conflict stays until the next stamp).
 */
export function stampedAt(stamp: string | undefined, rowRevision: string | undefined): boolean {
  return Boolean(stamp) && newestOf(rowRevision, { revision: stamp! }) === 'room'
    && newestOf(stamp, { revision: rowRevision ?? '' }) === 'room';
}

const ABSENT = '';

/** Everything a workflow holds that a save can change, each thing by a key of its own with the text it is compared by. */
function comparedParts(workflow: Workflow): Map<string, string> {
  const parts = new Map<string, string>();
  for (const node of workflow.nodes ?? []) parts.set(`node ${node.id}`, stableJson(node));
  const edges = inLinkOrder(workflow.edges ?? []);
  // A link is compared by its rank among the links into its input: the numbers
  // differ between a row saved before links had places and a tab that gave them some.
  const ranks = new Map<number, number>();
  for (const indexes of linksPerInput(edges)) indexes.forEach((index, rank) => ranks.set(index, rank));
  edges.forEach((edge, index) => {
    if (!edge?.from || !edge.to) return;
    const ends = `link ${edge.from.node}:${edge.from.output}->${edge.to.node}:${edge.to.input}`;
    parts.set(ends, stableJson({ ...edge, order: ranks.get(index) }));
  });
  for (const comment of workflow.comments ?? []) parts.set(`comment ${comment.id}`, stableJson(comment));
  parts.set('name', stableJson(workflow.name));
  parts.set('description', stableJson(workflow.description || null));
  parts.set('parameters', stableJson(workflow.parameters ?? []));
  return parts;
}

/**
 * For a refused save: whether `mine`, the content being saved, already holds
 * everything the row changed since `base`, the content this tab last saved.
 * True when every node, link, comment, the name, the description and the
 * parameters are in the row as they were in `base` or as they are in `mine`.
 * Writing `mine` over such a row loses nothing, whoever saved it. Something
 * the row lacks counts as a value too: a deletion made elsewhere of a thing
 * `mine` still holds answers false. All three are read the same way (as a row
 * that stored them is read back).
 */
export function holdsRow(base: Workflow, mine: Workflow, row: Workflow): boolean {
  const before = comparedParts(base);
  const here = comparedParts(mine);
  const there = comparedParts(row);
  for (const key of new Set([...before.keys(), ...here.keys(), ...there.keys()])) {
    const value = there.get(key) ?? ABSENT;
    if (value !== (before.get(key) ?? ABSENT) && value !== (here.get(key) ?? ABSENT)) return false;
  }
  return true;
}

/**
 * holdsRow for a tab at `tabRevision` that knows this stamp of its room. A tab
 * at a revision from before the stamp does not hold the room's last save as
 * its own: what it last saved says nothing about who changed what since, so
 * for such a tab only the stamp counts.
 */
export function tabHoldsRow(
  stamp: { revision: string } | null, tabRevision: string | undefined, base: Workflow, mine: Workflow, row: Workflow,
): boolean {
  if (stamp && newestOf(stamp.revision, { revision: tabRevision ?? '' }) !== 'room') return false;
  return holdsRow(base, mine, row);
}

roomRule.current = { newestOf, stampedAt, tabHoldsRow };
