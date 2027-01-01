// The audit log of the workflows on this computer is written with the browser's
// record: each write tells what it replaced (LocalWorkflowWriter), and what
// differs is an entry. Loaded with the first write that replaces something.

import { collabHostOf } from '../../api/remoteBase';
import { isTunnelGuest } from '../../auth/identity';
import type { Workflow } from '../../types';
import type { Replaced } from '../workflow/localWorkflowStore';
import { normalizeWorkflow } from '../workflow/openWorkflow';
import { together } from './auditEntries';
import { logHere } from './logHere';
import type { OthersTurn } from './othersTurns';
import { cutLists, isEmpty, workflowChanges, type WorkflowChanges } from './workflowChanges';

function log(id: string, saves: Array<WorkflowChanges | null>, who: { assistant?: boolean; by_others?: boolean }): void {
  const changes = cutLists(together(saves.filter(save => save !== null)));
  if (!isEmpty(changes)) logHere(id, 'update', { changes, ...who });
}

/** `byAssistant` are the workflows whose write takes a change of the assistant's along, `turns` what others in a session did. */
export function logReplaced(
  replaced: readonly Replaced[], byAssistant: ReadonlySet<string>, turns: ReadonlyMap<string, readonly OthersTurn[]>,
): void {
  // To the host's backend a tunnel guest is a visitor. A workflow joined at another host has its log there.
  if (isTunnelGuest()) return;
  for (const [stored, now] of replaced) {
    if (collabHostOf(now.id)) continue;
    const own: Array<WorkflowChanges | null> = [];
    const others: Array<WorkflowChanges | null> = [];
    let reached: Workflow = normalizeWorkflow(stored);
    for (const { from, to } of turns.get(now.id) ?? []) {
      own.push(workflowChanges(reached, from));
      others.push(workflowChanges(from, to));
      reached = to;
    }
    own.push(workflowChanges(reached, now));
    log(now.id, own, byAssistant.has(now.id) ? { assistant: true } : {});
    log(now.id, others, { by_others: true });
  }
}
