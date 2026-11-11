// Latest per-node run previews of local runs, read by BioNode to render inline
// output previews. Keyed by (root-level) node id. Derived from the runs store
// and re-published only when a preview changes, not on every node status.

import { selectAtom } from 'jotai/utils';
import { deriveLatestPreviews, type NodePreviewRef } from '../utils/nodePreview';
import { runsAtom } from './runs';

function samePreviews(a: Record<string, NodePreviewRef>, b: Record<string, NodePreviewRef>): boolean {
  const keys = Object.keys(a);
  if (keys.length !== Object.keys(b).length) return false;
  return keys.every(nodeId => {
    const left = a[nodeId];
    const right = b[nodeId];
    return right !== undefined && left.runId === right.runId && left.path === right.path;
  });
}

export const nodePreviewsAtom = selectAtom(
  runsAtom,
  runs => deriveLatestPreviews(runs.filter(run => run.options?.cloud !== true)),
  samePreviews,
);
