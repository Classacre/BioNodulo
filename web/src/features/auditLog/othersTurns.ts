// What the others in a session did to the workflows of this computer since they
// were last written, so that the audit log does not put it down to the person
// who sits here: that person's editor writes the workflow for everybody.

import type { Workflow } from '../../types';

/** The workflow before and after what others did, with nothing of this person's between the two. */
export interface OthersTurn { from: Workflow; to: Workflow }

/** `last` is what the newest change of the turn was made from. */
let turns = new Map<string, Array<OthersTurn & { last: Workflow }>>();

/** The workflow's room changed it from `before` to `after`. */
export function noteOthersTurn(id: string, before: Workflow, after: Workflow): void {
  const known = turns.get(id) ?? [];
  const turn = known[known.length - 1];
  // Right behind another change of theirs, or the same one once more: React may work a change out twice.
  if (turn && (turn.to === before || turn.last === before)) {
    turn.last = before;
    turn.to = after;
    return;
  }
  turns.set(id, [...known, { from: before, last: before, to: after }]);
}

/** Hands over what is known, for the write that holds it. */
export function takeOthersTurns(): ReadonlyMap<string, readonly OthersTurn[]> {
  const taken = turns;
  turns = new Map();
  return taken;
}
