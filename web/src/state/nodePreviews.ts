// Latest per-node run previews of the open workflow's local runs, read by
// BioNode to render inline output previews. Keyed by (root-level) node id.
// Derived from the runs store and re-published only when a preview changes,
// not on every node status.

import { atom } from 'jotai';
import { selectAtom } from 'jotai/utils';
import { deriveLatestPreviews, type NodePreviewRef } from '../utils/nodePreview';
import { canvasRunScopeAtom, isRunOf, runsAtom } from './runs';

function samePreviews(a: Record<string, NodePreviewRef>, b: Record<string, NodePreviewRef>): boolean {
  const keys = Object.keys(a);
  if (keys.length !== Object.keys(b).length) return false;
  return keys.every(nodeId => {
    const left = a[nodeId];
    const right = b[nodeId];
    return right !== undefined && left.runId === right.runId && left.path === right.path;
  });
}

// On its own, so that an edit of the workflow does not derive the previews anew.
const localWorkflowIdAtom = atom(get => {
  const { workflow, editorMode } = get(canvasRunScopeAtom);
  return editorMode ? undefined : workflow?.id;
});

/** The same runs canvasRunAtom takes a local run from; which of them decides is up to deriveLatestPreviews. */
export const nodePreviewsAtom = selectAtom(
  atom(get => {
    const workflowId = get(localWorkflowIdAtom);
    return get(runsAtom).filter(run => run.options?.cloud !== true && isRunOf(run, workflowId));
  }),
  deriveLatestPreviews,
  samePreviews,
);
