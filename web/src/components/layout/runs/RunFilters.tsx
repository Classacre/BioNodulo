import { useRef, type KeyboardEvent } from 'react';
import type { TFunction } from 'i18next';
import { isActiveRun } from '../../../state/runs';
import type { RunRecord } from '../../../types';
import { runDisplayStatus } from '../../../utils/runDisplay';
import '../../../i18n/locales/en-surfaces/runsDrawer';

export type RunFilter = 'all' | 'running' | 'finished' | 'failed' | 'cancelled' | 'interrupted';

const FILTER_KEYS: Record<RunFilter, string> = {
  all: 'runsDrawer.filters.all',
  running: 'runsDrawer.filters.running',
  finished: 'runsDrawer.filters.finished',
  failed: 'runsDrawer.filters.failed',
  cancelled: 'runsDrawer.filters.cancelled',
  interrupted: 'runsDrawer.filters.interrupted',
};

/** Whether a run is listed under `filter`. Queued runs count as running: both can be stopped. */
export function matchesRunFilter(run: RunRecord, filter: RunFilter): boolean {
  if (filter === 'all') return true;
  if (filter === 'running') return isActiveRun(run);
  return runDisplayStatus(run) === filter;
}

export function countRunFilters(runs: readonly RunRecord[]): Record<RunFilter, number> {
  const counts: Record<RunFilter, number> = { all: runs.length, running: 0, finished: 0, failed: 0, cancelled: 0, interrupted: 0 };
  for (const run of runs) {
    for (const filter of ['running', 'finished', 'failed', 'cancelled', 'interrupted'] as const) {
      if (matchesRunFilter(run, filter)) counts[filter] += 1;
    }
  }
  return counts;
}

/**
 * Status chips with counts in a grid of three columns, a radio group. Runs
 * stopped by an engine restart get their own chip only while there are any.
 */
export default function RunFilters({ runs, value, onChange, t }: {
  runs: readonly RunRecord[];
  value: RunFilter;
  onChange: (filter: RunFilter) => void;
  t: TFunction;
}) {
  const counts = countRunFilters(runs);
  const filters: RunFilter[] = ['all', 'running', 'finished', 'failed', 'cancelled'];
  if (counts.interrupted > 0 || value === 'interrupted') filters.push('interrupted');
  const group = useRef<HTMLDivElement>(null);

  // Arrow keys move the choice from chip to chip in reading order, as in any radio group.
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const step = event.key === 'ArrowRight' || event.key === 'ArrowDown' ? 1
      : event.key === 'ArrowLeft' || event.key === 'ArrowUp' ? -1 : 0;
    if (!step && event.key !== 'Home' && event.key !== 'End') return;
    event.preventDefault();
    const index = filters.indexOf(value);
    const next = event.key === 'Home' ? 0 : event.key === 'End' ? filters.length - 1
      : (index + step + filters.length) % filters.length;
    onChange(filters[next]);
    group.current?.querySelectorAll<HTMLButtonElement>('[role="radio"]')[next]?.focus();
  };

  return (
    <div
      ref={group}
      className="run-filters"
      role="radiogroup"
      aria-label={t('runsDrawer.statusFilterLabel')}
      onKeyDown={onKeyDown}
    >
      {filters.map(filter => (
        <button
          key={filter}
          type="button"
          role="radio"
          aria-checked={value === filter}
          tabIndex={value === filter ? 0 : -1}
          className={`run-filter is-${filter}`}
          onClick={() => onChange(filter)}
        >
          {t(FILTER_KEYS[filter])}{' '}
          <span className="run-filter-count">{counts[filter]}</span>
        </button>
      ))}
    </div>
  );
}
