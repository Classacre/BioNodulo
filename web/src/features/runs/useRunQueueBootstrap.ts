// The finished runs of the local engine, read when the editor starts, with the
// end of the newest one's log; the runs that wait or run come with the
// socket's snapshot (runSnapshot). The hosted editor has no local engine: its
// runs are cloud runs, restored by features/cloudRuns.

import { useEffect } from 'react';
import type { TFunction } from 'i18next';
import { getDefaultStore } from 'jotai';
import { useTranslation } from 'react-i18next';
import { apiGet } from '../../api/client';
import { storedLogRunsAtom } from '../../state/logs';
import { setRuns } from '../../state/runs';
import type { RunRecord } from '../../types';
import { runRecordsFromQueueAndHistory } from './runActions';

/** Finished runs the console lists at start; the log of all but the newest is read when it is opened. */
export const CONSOLE_START_RUNS = 10;

/** Adds the finished runs the list lacks, each at its place in the order of the history. */
export async function loadHistory(t: TFunction): Promise<RunRecord[]> {
  const history = runRecordsFromQueueAndHistory(null, await apiGet<unknown>('/api/history').catch(() => null), t('console.untitledWorkflow'));
  setRuns(previous => {
    const runs = [...previous];
    let place = runs.length;
    for (const run of [...history].reverse()) {
      const known = runs.findIndex(other => other.run_id === run.run_id);
      if (known >= 0) place = known;
      else runs.splice(place, 0, run);
    }
    return runs;
  });
  return history;
}

export function useRunQueueBootstrap(enabled: boolean): void {
  const { t } = useTranslation();
  useEffect(() => {
    if (!enabled) return;
    void loadHistory(t).then(history => {
      // A run that was cancelled while it waited never started and has no log.
      const started = history.filter(run => run.start_time).slice(0, CONSOLE_START_RUNS).map(run => run.run_id);
      if (started.length === 0) return;
      getDefaultStore().set(storedLogRunsAtom, started);
      void import('./runLogs').then(({ ensureRunLog }) => ensureRunLog(started[0]))
        .catch(() => { /* the console reads it when the run is opened */ });
    });
  }, [enabled, t]);
}
