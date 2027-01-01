// Adds to the audit log of a workflow of the desktop app. The editor keeps
// these workflows, so it says what was done to them; the backend adds the runs.
// What cannot be written is told in the console only.

import { apiPost } from '../../api/client';
import { logError } from '../../state/logging';
import { personName } from '../workflow/whereKept';
import type { WorkflowChanges } from './workflowChanges';

export function logHere(
  workflowId: string, action: 'create' | 'update' | 'version_save' | 'version_restore' | 'version_delete',
  more: { changes?: WorkflowChanges; assistant?: boolean; by_others?: boolean } = {},
): Promise<void> {
  return apiPost<void>('api/workflow_audit', { workflow_id: workflowId, action, person: personName(), ...more })
    .catch((error: unknown) => logError('auditLog.write', error));
}
