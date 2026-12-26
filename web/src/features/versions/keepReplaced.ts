// The states of the workflows on this computer that a save replaces, handed to
// the app's backend to keep as versions (bionodulo/workflow/versions.py). The
// backend decides whether one is due; what it says about the next one is
// remembered here, so an edit burst does not send the workflow with every
// save. Nothing of this holds up a save, and one that fails is tried again
// with a later save. Loaded with the first save that replaces something.

import type { Workflow as WorkflowDocument } from '@bionodulo/contract';
import { collabHostOf } from '../../api/remoteBase';
import { isTunnelGuest } from '../../auth/identity';
import { logError } from '../../state/logging';
import type { Replaced } from '../workflow/localWorkflowStore';
import { normalizeWorkflow, workflowSaveKey } from '../workflow/openWorkflow';
import { keepOnThisComputer } from './versionStores';

/** How long a backend that did not answer is left alone. */
const AFTER_FAILURE_MS = 60_000;
const nextAt = new Map<string, number>();

/** Whether a workflow only got another name or description, which are no part of a version. */
function onlyWords([before, now]: Replaced): boolean {
  return workflowSaveKey({ ...normalizeWorkflow(before), name: now.name, description: now.description }) === workflowSaveKey(now);
}

/** What a write of the browser's record replaced; before it, the record was last written at `savedAt`. */
export function keepReplaced(replaced: readonly Replaced[], savedAt?: string): void {
  // To the host's backend a tunnel guest is a visitor. A workflow joined at another host has its versions there.
  if (isTunnelGuest()) return;
  for (const change of replaced) {
    const [workflow, { id }] = change;
    if (collabHostOf(id) || Date.now() < (nextAt.get(id) ?? 0) || onlyWords(change)) continue;
    nextAt.set(id, Date.now() + AFTER_FAILURE_MS);
    keepOnThisComputer(workflow as unknown as WorkflowDocument, { kind: 'replaced', saved_at: savedAt })
      .then(answer => nextAt.set(id, Date.now() + answer.next_in * 1000))
      .catch((error: unknown) => logError('versions.keepReplaced', error));
  }
}

/** For tests: forgets what the backend said. */
export function forgetWhatIsDue(): void {
  nextAt.clear();
}
