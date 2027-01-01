// What the last run left on a step: its values and the names of its files, one
// of them as it looks (a picture, the first rows or lines), and the eye in the
// header that lists them, after a run on this computer as after one in the
// cloud. All read the runs themselves, so the memoized node does not re-render
// when run history changes; the node auto-sizes to fit, and the steps below make
// room (hooks/useResultRoom).
// Not needed before a workflow has run, so BioNode loads it with the first run.
import { useLayoutEffect, useRef } from 'react';
import { useAtomValue } from 'jotai';
import NodeRunResult from '../../features/runFeedback/NodeRunResult';
import { resultsWorkflowIdAtom, watchResultSize } from '../../features/runFeedback/measureResults';
import { resultSizeKey } from '../../features/runFeedback/resultSizes';
import { pageOnStep, shownOnStep, useStepResults } from '../../features/runFeedback/stepResults';
import CloudFiles from './CloudFiles';
import NodePreview from './NodePreview';

export { default as NodeResultMenu } from './NodeResultMenu';

export default function NodeResults({ viewId, nodeId }: { viewId: string; nodeId: string }) {
  const ref = useRef<HTMLDivElement>(null);
  // The step can stay mounted when another workflow with the same ids is opened.
  const key = resultSizeKey(useAtomValue(resultsWorkflowIdAtom), viewId);
  useLayoutEffect(() => (ref.current ? watchResultSize(key, ref.current) : undefined), [key]);
  const found = useStepResults(nodeId);
  // The frame below names the only result of a step. Its name twice in a row says nothing more.
  const named = found?.results.length === 1 && (shownOnStep(found).length > 0 || pageOnStep(found) !== undefined);
  return (
    <div ref={ref} className="bio-node-results">
      {found?.place === 'cloud' ? !named && <CloudFiles results={found.results} />
        : <NodeRunResult nodeId={nodeId} namedFor={named ? found.runId : undefined} files={found?.results} />}
      <NodePreview nodeId={nodeId} />
    </div>
  );
}
