// What the last run left on a step: values and files, and a preview of one (a
// picture, the first rows or lines, a chip), and the eye in its header that
// lists them. All read the runs themselves, so the memoized node does not
// re-render when run history changes; the node auto-sizes to fit, and the steps
// below make room (hooks/useResultRoom).
// Not needed before a workflow has run, so BioNode loads it with the first run.
import { useLayoutEffect, useRef } from 'react';
import { useAtomValue } from 'jotai';
import NodeRunResult from '../../features/runFeedback/NodeRunResult';
import { resultsWorkflowIdAtom, watchResultSize } from '../../features/runFeedback/measureResults';
import { resultSizeKey } from '../../features/runFeedback/resultSizes';
import NodePreview from './NodePreview';

export { default as NodeResultMenu } from './NodeResultMenu';

export default function NodeResults({ viewId, nodeId }: { viewId: string; nodeId: string }) {
  const ref = useRef<HTMLDivElement>(null);
  // The step can stay mounted when another workflow with the same ids is opened.
  const key = resultSizeKey(useAtomValue(resultsWorkflowIdAtom), viewId);
  useLayoutEffect(() => (ref.current ? watchResultSize(key, ref.current) : undefined), [key]);
  return (
    <div ref={ref} className="bio-node-results">
      <NodeRunResult nodeId={nodeId} />
      <NodePreview nodeId={nodeId} />
    </div>
  );
}
