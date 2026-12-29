import { useMemo } from 'react';
import { useAtomValue } from 'jotai';
import { olderRunsAtom, useRuns } from '../../state/runs';
import type { RunRecord } from '../../types';

/** The older runs read so far (olderRuns.ts reads them), without those the run list has as well. */
export function useOlderRuns(): RunRecord[] {
  const runs = useRuns();
  const older = useAtomValue(olderRunsAtom);
  return useMemo(() => {
    const listed = new Set(runs.map(run => run.run_id));
    return older.some(run => listed.has(run.run_id)) ? older.filter(run => !listed.has(run.run_id)) : older;
  }, [runs, older]);
}
