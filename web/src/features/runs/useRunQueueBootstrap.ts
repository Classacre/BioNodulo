// The local engine's queue and recent history, read once when the editor
// starts, with the log lines of the newest runs. The hosted editor has no local
// engine: its runs are cloud runs, restored by features/cloudRuns.

import { useEffect } from 'react';
import { useTranslation } from 'react-i18next';
import { apiGet } from '../../api/client';
import { appendHistoryLogs } from '../../state/logs';
import { setRuns } from '../../state/runs';
import type { LogEntry } from '../../types';
import { runRecordsFromQueueAndHistory } from './runActions';

/** Runs whose log lines are fetched at start, newest first. */
export const BOOTSTRAP_LOG_RUNS = 10;

export function useRunQueueBootstrap(enabled: boolean): void {
  const { t } = useTranslation();
  useEffect(() => {
    if (!enabled) return;
    Promise.all([
      apiGet<unknown>('/api/queue').catch(() => null),
      apiGet<unknown>('/api/history').catch(() => null),
    ]).then(([queueData, historyData]) => {
      const runs = runRecordsFromQueueAndHistory(queueData, historyData, t('console.untitledWorkflow'));
      setRuns(runs);
      for (const run of runs.slice(0, BOOTSTRAP_LOG_RUNS)) {
        apiGet<{ logs?: Array<Record<string, unknown>> }>(`/api/runs/${encodeURIComponent(run.run_id)}/logs`)
          .then(data => {
            if (!data || !Array.isArray(data.logs)) return;
            appendHistoryLogs(data.logs.map((line): LogEntry => ({
              run_id: String(line.run_id || run.run_id),
              node_id: String(line.node_id || 'engine'),
              level: (line.level as LogEntry['level']) || 'info',
              message: String(line.message || ''),
              timestamp: String(line.timestamp || new Date().toISOString()),
            })));
          })
          .catch(() => { /* a run without logs keeps its record */ });
      }
    }).catch(() => { /* offline */ });
  }, [enabled, t]);
}
