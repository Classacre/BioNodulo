// Run status at the right end of a node's header: a spinner and elapsed time
// while the node runs, then a check, a "cached" or "skipped" tag, an error
// mark, or "outdated" once the result is from before the last change. A node that never ran, or that is muted or bypassed, shows nothing.

import { memo, useSyncExternalStore } from 'react';
import { useAtomValue } from 'jotai';
import { useReactFlow } from '@xyflow/react';
import { useTranslation } from 'react-i18next';
import Icon from '../../components/ui/Icon';
import { formatElapsed } from '../../utils/runTime';
import { nodeResultAtomFamily, type NodeResult } from './runResults';

// One shared one-second clock for every running node. It ticks only while at
// least one running badge is mounted.
const tickListeners = new Set<() => void>();
let tickTimer: number | undefined;
let tickNow = Date.now();

function subscribeTick(listener: () => void): () => void {
  tickListeners.add(listener);
  if (tickTimer === undefined) {
    tickNow = Date.now();
    tickTimer = window.setInterval(() => {
      tickNow = Date.now();
      tickListeners.forEach(notify => notify());
    }, 1000);
  }
  return () => {
    tickListeners.delete(listener);
    if (tickListeners.size === 0 && tickTimer !== undefined) {
      window.clearInterval(tickTimer);
      tickTimer = undefined;
    }
  };
}

function readTick(): number {
  return tickNow;
}

/** The time since `since`, ticking every second. */
export function Elapsed({ since }: { since: string }) {
  const now = useSyncExternalStore(subscribeTick, readTick, readTick);
  const started = Date.parse(since);
  return <span className="node-run-badge-time" aria-hidden="true">{formatElapsed(Number.isFinite(started) ? Math.max(0, now - started) : 0)}</span>;
}

interface NodeRunBadgeProps {
  nodeId: string;
  /** Muted and bypassed nodes do not run, so they carry no run status. */
  inactive?: boolean;
}

function useSkipTitle(result: NodeResult): string {
  const { t } = useTranslation();
  const rf = useReactFlow();
  switch (result.skipReason) {
    case 'upstream-failed': {
      if (!result.failedNodeId) return t('runFeedback.skippedStopped');
      const data = rf.getNode(result.failedNodeId)?.data as { g?: { title?: string } } | undefined;
      return t('runFeedback.skippedUpstream', { node: data?.g?.title || result.failedNodeId });
    }
    case 'cancelled':
      return t('runFeedback.skippedCancelled');
    case 'interrupted':
      return t('runFeedback.skippedRestart');
    case 'inactive-branch':
      return t('runFeedback.skippedBranch');
    default:
      return t('runFeedback.skippedTitle');
  }
}

function SkippedBadge({ result }: { result: NodeResult }) {
  const { t } = useTranslation();
  const title = useSkipTitle(result);
  return <span className="node-run-badge is-skipped" title={title} aria-label={title}>{t('runFeedback.skippedTag')}</span>;
}

/** A step that failed and is tried again. It would look like one that simply takes long. */
function AttemptBadge({ attempt, since }: { attempt: NonNullable<NodeResult['attempt']>; since: string | null }) {
  const { t } = useTranslation();
  const label = t('runFeedback.attempt', { number: attempt.number, of: attempt.of });
  const why = attempt.error ? t('runFeedback.attemptFailed', { number: attempt.number - 1, reason: attempt.error }) : '';
  const title = [label, why].filter(Boolean).join('\n');
  return (
    <span className="node-run-badge is-running is-retrying" role="img" aria-label={title} title={title}>
      <Icon name="spinner" size={11} className="node-run-badge-icon" />
      <span className="node-run-badge-attempt" aria-hidden="true">{label}</span>
      {since && <Elapsed since={since} />}
    </span>
  );
}

function NodeRunBadge({ nodeId, inactive = false }: NodeRunBadgeProps) {
  const { t } = useTranslation();
  const result = useAtomValue(nodeResultAtomFamily(nodeId));
  if (!result || inactive) return null;
  if (result.stale && (result.status === 'completed' || result.status === 'cached')) {
    return <span className="node-run-badge is-stale" title={t('runFeedback.staleTitle')}>{t('runFeedback.staleTag')}</span>;
  }
  switch (result.status) {
    // Not a live region: the elapsed time changes every second, and a screen
    // reader would read each change aloud for every running node. The run's
    // own message in the island announces that it is running.
    case 'running':
      if (result.stopping) {
        return (
          <span className="node-run-badge is-running" role="img" aria-label={t('runFeedback.stoppingLabel')} title={t('runFeedback.stoppingLabel')}>
            <Icon name="spinner" size={11} className="node-run-badge-icon" />
            <span className="node-run-badge-time" aria-hidden="true">{t('runFeedback.stoppingLabel')}</span>
          </span>
        );
      }
      if (result.attempt) return <AttemptBadge attempt={result.attempt} since={result.startedAt} />;
      return (
        <span className="node-run-badge is-running" role="img" aria-label={t('runFeedback.runningLabel')} title={t('runFeedback.runningLabel')}>
          <Icon name="spinner" size={11} className="node-run-badge-icon" />
          {result.startedAt && <Elapsed since={result.startedAt} />}
        </span>
      );
    case 'cached':
      return <span className="node-run-badge is-cached" title={t('runFeedback.cachedTitle')}>{t('runFeedback.cachedTag')}</span>;
    case 'error':
      return (
        <span className="node-run-badge is-error" role="img" aria-label={t('runFeedback.failedLabel')} title={t('runFeedback.failedLabel')}>
          <Icon name="warning" size={11} className="node-run-badge-icon" />
        </span>
      );
    case 'skipped':
      return <SkippedBadge result={result} />;
    case 'completed':
      return (
        <span className="node-run-badge is-completed" role="img" aria-label={t('runFeedback.completedLabel')} title={t('runFeedback.completedLabel')}>
          <Icon name="check" size={11} className="node-run-badge-icon" />
        </span>
      );
    default:
      return null;
  }
}

export default memo(NodeRunBadge);
