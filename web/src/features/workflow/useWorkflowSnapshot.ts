import { useEffect, useRef } from 'react';
import { logError } from '../../state/logging';
import { refreshRecentThumbnail } from '../../state/recentWorkflows';
import type { Workflow } from '../../types';
import { LOCAL_BROWSER_STORAGE_SCOPE, type BrowserStorageScope } from '../../utils/browserStorageScope';
import { renderRecentThumbnail } from '../../utils/workflowThumbnail';

/** Edits must pause this long before the open workflow is pictured again. */
export const SNAPSHOT_DELAY_MS = 5000;

/**
 * Keeps two pictures of the open workflow current once its edits pause: the
 * thumbnail in the list of recent workflows, and, in a collaboration session,
 * the snapshot that someone joining later starts from. Neither saves the
 * workflow; that happens on every change.
 */
export function useWorkflowSnapshot({ workflow, collabActive, publishCollabSnapshot, storageScope = LOCAL_BROWSER_STORAGE_SCOPE }: {
  workflow: Workflow;
  collabActive: boolean;
  publishCollabSnapshot: (workflow: Workflow) => Promise<void>;
  storageScope?: BrowserStorageScope;
}): void {
  const latest = useRef({ publishCollabSnapshot, storageScope });
  latest.current = { publishCollabSnapshot, storageScope };
  // The workflow as it was when it was last pictured, or first shown.
  const pictured = useRef(workflow);
  const scopeIdentity = storageScope.identity;
  useEffect(() => {
    const previous = pictured.current;
    if (previous.id !== workflow.id) {
      // Another tab came on screen: nothing about it has changed yet.
      pictured.current = workflow;
      return;
    }
    if (previous.name === workflow.name && previous.nodes === workflow.nodes
      && previous.edges === workflow.edges && previous.groups === workflow.groups) return;
    const timer = setTimeout(() => {
      pictured.current = workflow;
      if (collabActive) {
        latest.current.publishCollabSnapshot(workflow).catch(err => logError('workflow.snapshot.collab', err));
      }
      if (workflow.id && workflow.nodes.length > 0) {
        const thumbnail = renderRecentThumbnail(workflow);
        if (thumbnail) {
          refreshRecentThumbnail(workflow.id, thumbnail, { name: workflow.name, nodeCount: workflow.nodes.length },
            latest.current.storageScope);
        }
      }
    }, SNAPSHOT_DELAY_MS);
    // A change of storage owner drops a picture still waiting: it shows the previous owner's workflow.
    return () => clearTimeout(timer);
  }, [workflow, collabActive, scopeIdentity]);
}
