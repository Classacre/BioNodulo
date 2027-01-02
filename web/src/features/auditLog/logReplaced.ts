// The audit log of the workflows on this computer is written with the browser's
// record: each write tells what it replaced (LocalWorkflowWriter), and what
// differs is an entry. So is what a workflow that is new in the record brings
// with it. Loaded with the first write that changes something.

import { collabHostOf } from '../../api/remoteBase';
import { isTunnelGuest } from '../../auth/identity';
import type { Replaced } from '../workflow/localWorkflowStore';
import { normalizeWorkflow } from '../workflow/openWorkflow';
import { together } from './auditEntries';
import { logHere } from './logHere';
import type { OthersTurn } from './othersTurns';
import { cutLists, isEmpty, workflowChanges, type WorkflowChanges } from './workflowChanges';

/** What several steps of one write changed, null when they changed nothing. */
function asOne(saves: Array<WorkflowChanges | null>): WorkflowChanges | null {
  const changes = cutLists(together(saves.filter(save => save !== null)));
  return isEmpty(changes) ? null : changes;
}

/**
 * `ofAssistant` are the workflows whose write takes a change of the
 * assistant's along, `turns` what others in a session did or is logged
 * already. Resolves once the entries are written, or could not be.
 */
export async function logReplaced(
  replaced: readonly Replaced[], ofAssistant: ReadonlySet<string>, turns: ReadonlyMap<string, readonly OthersTurn[]>,
): Promise<void> {
  // To the host's backend a tunnel guest is a visitor. A workflow joined at another host has its log there.
  if (isTunnelGuest()) return;
  const entries: Array<Promise<void>> = [];
  for (const [stored, now] of replaced) {
    if (collabHostOf(now.id)) continue;
    const own: Array<WorkflowChanges | null> = [];
    const others: Array<WorkflowChanges | null> = [];
    // The name a new workflow starts with is no change of it.
    let reached: unknown = stored ? normalizeWorkflow(stored) : { name: now.name, description: now.description };
    for (const { from, to, logged } of turns.get(now.id) ?? []) {
      own.push(workflowChanges(reached, from));
      if (!logged) others.push(workflowChanges(from, to));
      reached = to;
    }
    own.push(workflowChanges(reached, now));
    const [mine, theirs] = [asOne(own), asOne(others)];
    if (mine || !stored) {
      entries.push(logHere(now.id, stored ? 'update' : 'create', {
        ...(mine && { changes: mine }), ...(ofAssistant.has(now.id) && { assistant: true }),
      }));
    }
    if (theirs) entries.push(logHere(now.id, 'update', { changes: theirs, by_others: true }));
  }
  await Promise.all(entries);
}
