// The versions and the audit log of a workflow on this computer go with it: when the person
// removes it from Recently closed, which held its last copy. A workflow that is
// still open, in any window, or listed there a second time keeps them.

import { getDefaultStore } from 'jotai';
import { apiDelete } from '../../api/client';
import { cloudConfigAtom } from '../../state/appAtoms';
import { logError } from '../../state/logging';
import { openWorkflowNamesAtom } from '../../state/openTab';
import type { BrowserStorageScope } from '../../utils/browserStorageScope';
import { getClosedTabs, type ClosedTab } from '../workflow/closedTabs';
import { readStoredLocalWorkflows } from '../workflow/localWorkflowStore';

/** `removed` are the entries as they were taken off the list. A cloud workflow has a row, which stays. */
export function forgetVersionsOf(removed: readonly ClosedTab[], scope: BrowserStorageScope): void {
  const store = getDefaultStore();
  const ids = new Set(removed.filter(entry => entry.content).map(entry => entry.id));
  if (ids.size === 0 || store.get(cloudConfigAtom)?.editorMode) return;
  const still = [
    ...Object.keys(store.get(openWorkflowNamesAtom)), ...readStoredLocalWorkflows().workflows.map(workflow => workflow.id),
    ...getClosedTabs(scope).map(entry => entry.id),
  ];
  for (const id of still) ids.delete(id);
  for (const id of ids) {
    for (const kept of ['workflow_versions', 'workflow_audit']) {
      apiDelete(`api/${kept}?workflow_id=${encodeURIComponent(id)}`)
        .catch((error: unknown) => logError('versions.forget', error));
    }
  }
}
