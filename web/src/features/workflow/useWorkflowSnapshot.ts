import { useEffect, useRef } from 'react';
import { refreshRecentThumbnail } from '../../state/recentWorkflows';
import type { ObjectInfo, Workflow } from '../../types';
import { LOCAL_BROWSER_STORAGE_SCOPE, type BrowserStorageScope } from '../../utils/browserStorageScope';
import { renderRecentThumbnail } from '../../utils/workflowThumbnail';

/** Edits must pause this long before the open workflow is pictured again. */
export const SNAPSHOT_DELAY_MS = 5000;

/**
 * Keeps the picture of the open workflow current once its edits pause: the
 * thumbnail in the list of recent workflows. It does not save the workflow;
 * that happens on every change.
 */
export function useWorkflowSnapshot({ workflow, storageScope = LOCAL_BROWSER_STORAGE_SCOPE, objectInfo }: {
  workflow: Workflow;
  storageScope?: BrowserStorageScope;
  /** Colours the nodes of the picture by category, as on the canvas. */
  objectInfo?: ObjectInfo;
}): void {
  const latest = useRef({ storageScope, objectInfo });
  latest.current = { storageScope, objectInfo };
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
      if (workflow.id && workflow.nodes.length > 0) {
        const thumbnail = renderRecentThumbnail(workflow, latest.current.objectInfo);
        if (thumbnail) {
          refreshRecentThumbnail(workflow.id, thumbnail, { name: workflow.name, nodeCount: workflow.nodes.length },
            latest.current.storageScope);
        }
      }
    }, SNAPSHOT_DELAY_MS);
    // A change of storage owner drops a picture still waiting: it shows the previous owner's workflow.
    return () => clearTimeout(timer);
  }, [workflow, scopeIdentity]);
}
