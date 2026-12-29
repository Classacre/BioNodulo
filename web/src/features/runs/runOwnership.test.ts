import { act, renderHook } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, describe, expect, it } from 'vitest';
import { CLOUD_RUN_SUBMISSION_TIMEOUT_MS } from '../../api/website';
import { setRuns } from '../../state/runs';
import type { RunRecord } from '../../types';
import {
  isOwnRun,
  isOwnRunId,
  LOST_SUBMISSION_CLOCK_SLACK_MS,
  lostSubmissionRun,
  mayBeLostRun,
  OWN_RUNS_LIMIT,
  ownRunIdsAtom,
  rememberOwnRun,
  setOwnRunStorage,
  useOwnRunStorage,
} from './runOwnership';

const store = getDefaultStore();
const LOCAL = 'bionodulo.runs.own.v1';
const TEAM_A = '.cloud.user-1.team-a';
const TEAM_B = '.cloud.user-1.team-b';

function run(runId: string, status: RunRecord['status']): RunRecord {
  return {
    run_id: runId, workflow_id: 'wf', workflow_name: 'Flow', status, node_statuses: [], node_outputs: {},
    execution_plan: [], previews: {}, artifacts: {},
  };
}

const stored = (suffix: string) => JSON.parse(localStorage.getItem(`${LOCAL}${suffix}`) ?? 'null') as string[] | null;

afterEach(() => {
  setOwnRunStorage(null);
  store.set(ownRunIdsAtom, new Set<string>());
  setRuns([]);
  localStorage.clear();
});

describe('whether a run is this person\'s', () => {
  it('is decided by the runs this profile submitted', () => {
    expect(isOwnRun({ run_id: 'mine' }, new Set(['mine']))).toBe(true);
    expect(isOwnRun({ run_id: 'theirs' }, new Set(['mine']))).toBe(false);
    expect(isOwnRunId('mine')).toBe(false);
    rememberOwnRun('mine');
    expect(isOwnRunId('mine')).toBe(true);
    expect(isOwnRunId('theirs')).toBe(false);
  });

  it('is remembered across a reload, per account and team', () => {
    setOwnRunStorage(TEAM_A);
    rememberOwnRun('a-run');
    expect(stored(TEAM_A)).toEqual(['a-run']);

    // Another team in the same browser: the first team's runs are not its own.
    setOwnRunStorage(TEAM_B);
    expect(isOwnRunId('a-run')).toBe(false);
    rememberOwnRun('b-run');
    expect(stored(TEAM_B)).toEqual(['b-run']);

    // A reload: nothing in memory, the account is not known at first.
    setOwnRunStorage(null);
    expect(store.get(ownRunIdsAtom).size).toBe(0);
    setOwnRunStorage(TEAM_A);
    expect([...store.get(ownRunIdsAtom)]).toEqual(['a-run']);
  });

  it('keeps a run submitted before the account was known as own once it is known', () => {
    setOwnRunStorage('');
    rememberOwnRun('older');
    setOwnRunStorage(null);
    rememberOwnRun('early');
    setOwnRunStorage('');
    expect([...store.get(ownRunIdsAtom)]).toEqual(['older', 'early']);
    expect(stored('')).toEqual(['older', 'early']);
  });

  it('stores only runs that may still be going, and keeps ended ones for the session', () => {
    setOwnRunStorage('');
    rememberOwnRun('first');
    setRuns([run('first', 'completed')]);
    rememberOwnRun('second');
    expect(stored('')).toEqual(['second']);
    // A late end message of the first run still finds it own.
    expect(isOwnRunId('first')).toBe(true);
  });

  it('remembers a bounded number of runs, forgetting the oldest', () => {
    setOwnRunStorage('');
    for (let index = 0; index < OWN_RUNS_LIMIT + 5; index += 1) rememberOwnRun(`run-${index}`);
    const own = [...store.get(ownRunIdsAtom)];
    expect(own).toHaveLength(OWN_RUNS_LIMIT);
    expect(own[0]).toBe('run-5');
    expect(stored('')).toHaveLength(OWN_RUNS_LIMIT);
  });

  it('forgets ended runs first and never a run that is still waiting or going', () => {
    setOwnRunStorage('');
    // A sample sheet of 600 rows, after ten runs that ended.
    const ended = Array.from({ length: 10 }, (_, index) => run(`ended-${index}`, 'completed'));
    const batch = Array.from({ length: 600 }, (_, index) => run(`row-${index}`, index === 0 ? 'running' : 'pending'));
    setRuns([...batch].reverse().concat(ended));
    for (const item of [...ended, ...batch]) rememberOwnRun(item.run_id);

    const own = store.get(ownRunIdsAtom);
    expect(batch.every(item => own.has(item.run_id))).toBe(true);
    expect(ended.some(item => own.has(item.run_id))).toBe(false);
    expect(own.size).toBe(600);
    expect(isOwnRunId('row-0')).toBe(true);
    expect(stored('')).toHaveLength(600);
  });

  it('forgets ended runs before runs the run list does not know', () => {
    setOwnRunStorage('');
    for (let index = 0; index < OWN_RUNS_LIMIT; index += 1) rememberOwnRun(`unknown-${index}`);
    setRuns([run('ended', 'error')]);
    rememberOwnRun('ended');
    rememberOwnRun('newest');
    const own = store.get(ownRunIdsAtom);
    expect(own.size).toBe(OWN_RUNS_LIMIT);
    expect(own.has('ended')).toBe(false);
    expect(own.has('unknown-0')).toBe(false);
    expect(own.has('unknown-1')).toBe(true);
    expect(own.has('newest')).toBe(true);
  });

  it('keeps a run claimed before the run list has it, even when every other run is still going', () => {
    setOwnRunStorage('');
    const batch = Array.from({ length: OWN_RUNS_LIMIT }, (_, index) => run(`row-${index}`, 'pending'));
    setRuns([...batch].reverse());
    for (const item of batch) rememberOwnRun(item.run_id);
    rememberOwnRun('assistant-run');
    expect(isOwnRunId('assistant-run')).toBe(true);
    expect(isOwnRunId('row-0')).toBe(true);
  });

  it('keeps every stored run after a reload until the run list says which ended', () => {
    const many = Array.from({ length: OWN_RUNS_LIMIT + 100 }, (_, index) => `row-${index}`);
    localStorage.setItem(LOCAL, JSON.stringify(many));
    setOwnRunStorage('');
    expect(store.get(ownRunIdsAtom).size).toBe(many.length);
    expect(isOwnRunId('row-0')).toBe(true);
  });

  it('ignores a damaged stored list', () => {
    localStorage.setItem(LOCAL, '{"not":"a list"');
    setOwnRunStorage('');
    expect(store.get(ownRunIdsAtom).size).toBe(0);
    localStorage.setItem(`${LOCAL}${TEAM_A}`, JSON.stringify(['ok', 7, '', null]));
    setOwnRunStorage(TEAM_A);
    expect([...store.get(ownRunIdsAtom)]).toEqual(['ok']);
  });

  it('takes in the runs another window of the profile submits', () => {
    const { unmount } = renderHook(() => useOwnRunStorage(''));
    localStorage.setItem(LOCAL, JSON.stringify(['from-the-other-window']));
    act(() => { window.dispatchEvent(new StorageEvent('storage', { key: LOCAL })); });
    expect(isOwnRunId('from-the-other-window')).toBe(true);
    // Another account's list is not this one's.
    localStorage.setItem(`${LOCAL}${TEAM_B}`, JSON.stringify(['other-account']));
    act(() => { window.dispatchEvent(new StorageEvent('storage', { key: `${LOCAL}${TEAM_B}` })); });
    expect(isOwnRunId('other-account')).toBe(false);
    unmount();
  });
});

describe('the run of a cloud submission whose answer was lost', () => {
  const givenUpAt = Date.parse('2026-11-19T10:03:00Z');
  const sentAt = new Date(givenUpAt - CLOUD_RUN_SUBMISSION_TIMEOUT_MS + 2_000).toISOString();
  const lost = { workflowId: 'wf', knownRunIds: new Set(['restored']), givenUpAt };
  const summary = (id: string, patch: { workflowId?: string | null; createdAt?: string | null; mine?: boolean } = {}) => ({
    id, workflowId: 'wf', createdAt: sentAt, mine: true, ...patch,
  });

  it('is the one new run of the submitted workflow created while the request was out', () => {
    expect(lostSubmissionRun([summary('restored'), summary('admitted'), summary('elsewhere', { workflowId: 'wf-2' })], lost))
      .toBe('admitted');
  });

  it('is never a run that a teammate submitted, or one the website does not say who submitted', () => {
    expect(lostSubmissionRun([summary('teammate', { mine: false })], lost)).toBeNull();
    expect(lostSubmissionRun([summary('teammate', { mine: false }), summary('admitted')], lost)).toBe('admitted');
    // An older website does not say: a teammate may have started the same workflow meanwhile.
    const { mine: _mine, ...unsaid } = summary('unsaid');
    expect(lostSubmissionRun([unsaid], lost)).toBeNull();
  });

  it('is nobody\'s when two new runs of that workflow could be it', () => {
    expect(lostSubmissionRun([summary('admitted'), summary('teammate')], lost)).toBeNull();
  });

  it('is not a run created long before the request or after it was given up, or one without a time', () => {
    const early = new Date(givenUpAt - CLOUD_RUN_SUBMISSION_TIMEOUT_MS - LOST_SUBMISSION_CLOCK_SLACK_MS - 1_000).toISOString();
    const late = new Date(givenUpAt + LOST_SUBMISSION_CLOCK_SLACK_MS + 1_000).toISOString();
    expect(lostSubmissionRun([summary('hours-ago', { createdAt: early })], lost)).toBeNull();
    expect(lostSubmissionRun([summary('afterwards', { createdAt: late })], lost)).toBeNull();
    expect(lostSubmissionRun([summary('unknown', { createdAt: null })], lost)).toBeNull();
    expect(lostSubmissionRun([], lost)).toBeNull();
  });

  it('is not a run created before the request was sent, when that is known', () => {
    const requested = givenUpAt - 5_000;
    const at = (ms: number) => new Date(requested + ms).toISOString();
    const known = { ...lost, sentAt: requested };
    expect(lostSubmissionRun([summary('before', { createdAt: at(-LOST_SUBMISSION_CLOCK_SLACK_MS - 1_000) })], known)).toBeNull();
    // Within the slack for a clock that is off.
    expect(lostSubmissionRun([summary('admitted', { createdAt: at(-LOST_SUBMISSION_CLOCK_SLACK_MS + 1_000) })], known)).toBe('admitted');
    expect(mayBeLostRun(summary('restored', { createdAt: at(0) }), known)).toBe(false);
  });
});
