// Runs the open tab by the queue mode ("On change", "Instant"). It draws
// nothing; it is a component of its own so that what it follows (every edit of
// the open workflow, every run that ends) draws nothing else either.
import { memo, useMemo } from 'react';
import { useAtomValue } from 'jotai';
import { isTunnelGuest } from '../../auth/identity';
import { useQueueMode } from '../../hooks/workflow/useQueueMode';
import { cloudConfigAtom } from '../../state/appAtoms';
import { openWorkflowAtom } from '../../state/openTab';
import { runSubmittingAtom } from '../../state/runAtoms';
import { latestRunAtom } from '../../state/runs';
import type { Workflow } from '../../types';
import { runContentKey, useQueuePause } from './foreignContent';

const NOTHING_OPEN: Pick<Workflow, 'id' | 'nodes' | 'edges'> = { id: undefined, nodes: [], edges: [] };

/** `triggerRun` runs the open workflow as a queue mode does: refused quietly, never with a panel or a question. */
export const QueueModeRunner = memo(function QueueModeRunner({ triggerRun }: { triggerRun: () => Promise<unknown> }) {
  const workflow = useAtomValue(openWorkflowAtom) ?? NOTHING_OPEN;
  const config = useAtomValue(cloudConfigAtom);
  const submitting = useAtomValue(runSubmittingAtom);
  const latestRun = useAtomValue(latestRunAtom);
  // A tab in a room, or holding content from a room or the assistant, is run by a press only.
  const pause = useQueuePause(workflow.id);
  const contentKey = useMemo(
    () => runContentKey({ id: workflow.id, nodes: workflow.nodes, edges: workflow.edges }),
    [workflow.id, workflow.nodes, workflow.edges],
  );
  // The hosted editor has no queue of its own, and a guest of someone else's
  // host runs nothing of theirs by itself.
  const enabled = !config?.editorMode && !isTunnelGuest(config);
  useQueueMode({
    enabled,
    contentKey,
    submitting,
    paused: pause !== null,
    activeNodes: workflow.nodes,
    latestRun,
    activeWorkflowId: workflow.id,
    triggerRun,
  });
  return null;
});
