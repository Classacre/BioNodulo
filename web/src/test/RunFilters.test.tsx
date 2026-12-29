import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import i18n, { setLanguage } from '../i18n';
import RunFilters, { countRunFilters, matchesRunFilter } from '../components/layout/runs/RunFilters';
import type { RunRecord } from '../types';

function run(run_id: string, status: RunRecord['status'], partial: Partial<RunRecord> = {}): RunRecord {
  return { run_id, status, workflow_name: run_id, node_statuses: [], node_outputs: {}, execution_plan: [], previews: {}, artifacts: {}, ...partial };
}

const runs = [
  run('queued', 'pending'),
  run('running', 'running'),
  run('done-1', 'completed'),
  run('done-2', 'completed'),
  run('failed', 'error'),
  run('cancelled', 'cancelled'),
];

beforeEach(async () => {
  await setLanguage('en');
});

describe('RunFilters', () => {
  it('counts each status, with waiting runs among the running ones', () => {
    expect(countRunFilters(runs)).toEqual({ all: 6, running: 2, finished: 2, failed: 1, cancelled: 1, interrupted: 0 });
    expect(matchesRunFilter(runs[0], 'running')).toBe(true);
    expect(matchesRunFilter(runs[4], 'failed')).toBe(true);
    expect(matchesRunFilter(runs[4], 'finished')).toBe(false);
  });

  it('is one radio group with the words Running, Finished, Failed and Cancelled', () => {
    const onChange = vi.fn();
    const { container } = render(<RunFilters runs={runs} value="all" onChange={onChange} t={i18n.t} />);
    expect(container.querySelectorAll('.run-filters')).toHaveLength(1);
    const group = screen.getByRole('radiogroup', { name: 'Filter runs by status' });
    expect([...group.querySelectorAll('[role="radio"]')].map(radio => radio.textContent))
      .toEqual(['All 6', 'Running 2', 'Finished 2', 'Failed 1', 'Cancelled 1']);
    expect(screen.getByRole('radio', { name: 'All 6' })).toHaveAttribute('aria-checked', 'true');
    expect(group.textContent).not.toMatch(/Errors|Completed|Active/);
    fireEvent.click(screen.getByRole('radio', { name: 'Failed 1' }));
    expect(onChange).toHaveBeenCalledWith('failed');
  });

  it('moves the choice with the arrow keys and Home and End', () => {
    const onChange = vi.fn();
    render(<RunFilters runs={runs} value="finished" onChange={onChange} t={i18n.t} />);
    const checked = screen.getByRole('radio', { checked: true });
    expect(checked).toHaveAttribute('tabindex', '0');
    fireEvent.keyDown(checked, { key: 'ArrowRight' });
    expect(onChange).toHaveBeenLastCalledWith('failed');
    fireEvent.keyDown(checked, { key: 'ArrowLeft' });
    expect(onChange).toHaveBeenLastCalledWith('running');
    fireEvent.keyDown(checked, { key: 'End' });
    expect(onChange).toHaveBeenLastCalledWith('cancelled');
    fireEvent.keyDown(checked, { key: 'Home' });
    expect(onChange).toHaveBeenLastCalledWith('all');
  });

  it('gives runs stopped by an engine restart their own chip while there are any', () => {
    const stopped = run('restart', 'cancelled', { node_statuses: [{ node_id: 'a', status: 'skipped', skip_reason: 'interrupted' }] });
    render(<RunFilters runs={[...runs, stopped]} value="all" onChange={() => undefined} t={i18n.t} />);
    expect(screen.getByRole('radio', { name: 'Cancelled 1' })).toBeInTheDocument();
    expect(screen.getByRole('radio', { name: 'Stopped by restart 1' })).toBeInTheDocument();
  });
});
