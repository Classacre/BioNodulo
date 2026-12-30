// "Install and run": a Run press that waits for the tools of its workflow to
// be installed. The engine keeps install jobs in memory only, so a restart
// during an install leaves a job it no longer knows; the wait ends, says so,
// and Run works again in every tab. A press that waits can be ended by the
// person: Stop, or closing the progress message. The real run path and run
// gate, the real install helper, and an engine answered through the API client.
import { getDefaultStore } from 'jotai';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';

const api = vi.hoisted(() => ({ apiPost: vi.fn(), apiGet: vi.fn() }));
vi.mock('../api/client', async importOriginal => ({
  ...await importOriginal<typeof import('../api/client')>(),
  apiPost: api.apiPost,
  apiGet: api.apiGet,
}));
vi.mock('../state/logging', () => ({ logError: vi.fn() }));

import { ApiError } from '../api/client';
import type { CommandContext } from '../commands/context';
import { RUN_CONTROL_COMMANDS, stopActiveRun } from '../commands/definitions/runControl';
import { submitWorkflowRun, type RunSubmissionHost } from '../features/runs/runSubmission';
import { setLanguage } from '../i18n';
import { setSetting } from '../settings/store';
import { dismissAllNotifications, dismissNotification, getNotificationsSnapshot } from '../state/notifications';
import { openPanelsAtom } from '../state/layoutAtoms';
import { runSubmittingAtom } from '../state/runAtoms';
import { canvasRunScopeAtom, setRuns } from '../state/runs';
import type { InstallJobStatus, ObjectInfo, ResolveReport, RunRecord, Workflow } from '../types';

const store = getDefaultStore();
const objectInfo: ObjectInfo = {
  reader: { id: 'reader', display_name: 'Reader', category: 'IO', return_types: ['FASTQ'], return_names: ['reads'] },
};
const MISSING: ResolveReport = {
  missing_nodes: [], missing_packages: [], missing_r_packages: [], required_packages: ['fastp'], errors: [],
  missing_executables: [{ name: 'fastp', conda_package: 'fastp', node_types: ['reader'], message: '' }],
  env_id: 'env-1', env_ready: false, execution_ready: false, installable: true, has_issues: true, summary: '',
};
const READY: ResolveReport = { ...MISSING, missing_executables: [], env_ready: true, execution_ready: true, has_issues: false };
const wf = (id: string): Workflow => ({
  id, version: '2.0', app: 'bionodulo', name: id, description: '', outputs: {},
  nodes: [{ id: 'src', type: 'reader', position: [0, 0], params: {} }], edges: [],
});
const status = (state: string, percent = 40): InstallJobStatus => ({
  job_id: 'job-1', status: state, total_steps: 3, completed_steps: 1, current_step: 'Installing packages into environment...',
  message: 'Installing packages into environment...', errors: [], percent,
});
const notFound = () => new ApiError("Job 'job-1' not found", 404, 'Not Found', { detail: "Job 'job-1' not found" });

type Host = RunSubmissionHost & { submit: ReturnType<typeof vi.fn>; resolve: ReturnType<typeof vi.fn> };
function host(reports: ResolveReport[] = [MISSING, READY]): Host {
  const queue = [...reports];
  return {
    editorMode: false, objectInfo,
    validate: vi.fn(async () => ({ valid: true, errors: [] })),
    resolve: vi.fn(async () => queue.length > 1 ? queue.shift() : queue[0]),
    submit: vi.fn(async () => ({ run_id: 'run-1', status: 'pending' }) as RunRecord),
    cloudRuns: { poll: vi.fn(), rememberSource: vi.fn(), reconcileSubmission: vi.fn() },
  } as unknown as Host;
}

const toasts = () => getNotificationsSnapshot().map(note => [note.id, note.tone, String(note.title)]);
const progressShown = () => getNotificationsSnapshot().some(note => note.id === 'environment-install');

/** A press of Run on `workflow`; `settled` turns true once it is done. */
function press(workflow: Workflow, h: Host) {
  const state = { settled: false, started: [] as string[] };
  const done = submitWorkflowRun({ mode: 'local', workflow }, h).then(started => {
    state.settled = true;
    state.started = started;
  });
  return { state, done };
}

/** Install jobs the engine started. */
const installsStarted = () => api.apiPost.mock.calls.filter(([path]) => path === '/manager/ensure-workflow-env').length;

// The install code and the tools question load when first needed: loaded here
// once, so the timings below are the install's own.
beforeAll(async () => {
  await import('../hooks/workflow/environmentInstall');
  await import('../features/issues/toolsGate');
});

beforeEach(async () => {
  vi.useFakeTimers();
  api.apiPost.mockReset().mockImplementation(async (path: string) => (path === '/manager/ensure-workflow-env' ? { job_id: 'job-1' } : {}));
  api.apiGet.mockReset();
  await setLanguage('en');
  setSetting('bionodulo.dependencies.installOnRun', true);
  dismissAllNotifications();
  setRuns([]);
  store.set(openPanelsAtom, []);
  store.set(canvasRunScopeAtom, { workflow: null, editorMode: false, cloudSources: new Map() });
});
afterEach(async () => {
  // Nothing may be left waiting for the next test.
  await vi.advanceTimersByTimeAsync(120_000);
  vi.useRealTimers();
  setSetting('bionodulo.dependencies.installOnRun', false);
});

describe('an install job the engine no longer knows', () => {
  it('ends the wait with a message, and Run works again in every tab without a reload', async () => {
    api.apiGet.mockImplementation(async () => { throw notFound(); });
    const first = press(wf('wf-a'), host());
    await vi.advanceTimersByTimeAsync(10_000);
    expect(first.state.settled).toBe(true);
    expect(first.state.started).toEqual([]);
    expect(store.get(runSubmittingAtom)).toBe(false);
    expect(api.apiGet.mock.calls.length).toBeLessThanOrEqual(5);
    expect(progressShown()).toBe(false);
    expect(toasts()).toContainEqual(['environment-install-lost', 'error', 'The install was lost']);
    expect(getNotificationsSnapshot().find(note => note.id === 'environment-install-lost')?.message)
      .toBe("The app's engine no longer knows this install, for example because it restarted. Press Run or Install environment to start it again.");

    // Another tab: its tools are there, and its press runs.
    const other = host([READY]);
    const second = press(wf('wf-b'), other);
    await vi.advanceTimersByTimeAsync(0);
    await second.done;
    expect(second.state.started).toEqual(['run-1']);

    // The same workflow again: a new install is started, not the lost one waited on.
    api.apiGet.mockImplementation(async () => status('completed', 100));
    const again = press(wf('wf-a'), host());
    await vi.advanceTimersByTimeAsync(2_000);
    await again.done;
    expect(installsStarted()).toBe(2);
    expect(again.state.started).toEqual(['run-1']);
  });

  it('ends the wait when the engine does not answer at all for a minute', async () => {
    api.apiGet.mockImplementation(async () => { throw new TypeError('Failed to fetch'); });
    const pressed = press(wf('wf-a'), host());
    await vi.advanceTimersByTimeAsync(45_000);
    expect(pressed.state.settled).toBe(false);
    await vi.advanceTimersByTimeAsync(20_000);
    expect(pressed.state.settled).toBe(true);
    expect(pressed.state.started).toEqual([]);
    expect(store.get(runSubmittingAtom)).toBe(false);
    expect(toasts()).toContainEqual(['environment-install-lost', 'error', 'The install was lost']);
  });

  it('waits through a short outage and runs once the install is done', async () => {
    let calls = 0;
    api.apiGet.mockImplementation(async () => {
      calls += 1;
      if (calls <= 20) throw new TypeError('Failed to fetch');
      return calls < 23 ? status('running') : status('completed', 100);
    });
    const h = host();
    const pressed = press(wf('wf-a'), h);
    for (let step = 0; step < 30 && !pressed.state.settled; step += 1) await vi.advanceTimersByTimeAsync(1_500);
    expect(pressed.state.started).toEqual(['run-1']);
    expect(toasts()).toContainEqual([expect.any(String), 'success', 'Tools installed']);
  });
});

describe('an install the solver refused on a Mac', () => {
  const failed = (refused_tools?: string[][]) => ({ ...status('failed'), message: 'pixi lock failed', refused_tools });

  it.each([
    [[['manta 1.6.0'], ['samtools 1.23.1', 'fastp 0.24.0']],
      'Not available for this Mac: manta 1.6.0. These cannot be installed together on this Mac: samtools 1.23.1, fastp 0.24.0. '
      + 'Run the workflow on the cloud, or take out the steps that need them.'],
    [[['samtools 1.23.1', 'fastp 0.24.0']],
      'These cannot be installed together on this Mac: samtools 1.23.1, fastp 0.24.0. '
      + 'Run the workflow on the cloud, or put the steps that need them into separate workflows.'],
    [[], 'pixi lock failed'],
    [undefined, 'pixi lock failed'],
  ])('says in its message which tools were in the way, or else the reason of the engine: %j', async (refused, message) => {
    api.apiGet.mockImplementation(async () => failed(refused));
    const pressed = press(wf('wf-a'), host([MISSING]));
    await vi.advanceTimersByTimeAsync(2_000);
    expect(pressed.state.started).toEqual([]);
    expect(getNotificationsSnapshot().find(note => note.title === 'The tools could not be installed')?.message).toBe(message);
  });

  it('shortens a long reason in the middle: what failed stands first, the deepest cause last', async () => {
    api.apiGet.mockImplementation(async () => ({ ...failed(), message: `Error: seqkit ${'x'.repeat(900)} (os error 10061)` }));
    press(wf('wf-a'), host([MISSING]));
    await vi.advanceTimersByTimeAsync(2_000);
    const message = String(getNotificationsSnapshot().find(note => note.id === 'environment-install-failed')?.message);
    expect(message.length).toBeLessThan(520);
    expect(message).toMatch(/^Error: seqkit x+ … x+ \(os error 10061\)$/);
  });

  it('keeps the message until the next install, however long its person looks away', async () => {
    api.apiGet.mockImplementation(async () => failed());
    press(wf('wf-a'), host([MISSING]));
    await vi.advanceTimersByTimeAsync(600_000);
    expect(toasts()).toContainEqual(['environment-install-failed', 'error', 'The tools could not be installed']);

    api.apiGet.mockImplementation(async () => status('running'));
    press(wf('wf-a'), host([MISSING]));
    await vi.advanceTimersByTimeAsync(3_000);
    expect(toasts().map(([id]) => id)).not.toContain('environment-install-failed');
    api.apiGet.mockImplementation(async () => status('completed', 100));
  });
});

describe('a press that waits on an install', () => {
  it('ends when the person closes the progress message; the install goes on and its end is still told', async () => {
    let done = false;
    api.apiGet.mockImplementation(async () => status(done ? 'completed' : 'running', done ? 100 : 40));
    const pressed = press(wf('wf-a'), host());
    await vi.advanceTimersByTimeAsync(3_000);
    expect(progressShown()).toBe(true);
    expect(pressed.state.settled).toBe(false);

    dismissNotification('environment-install');
    await vi.advanceTimersByTimeAsync(0);
    expect(pressed.state.settled).toBe(true);
    expect(pressed.state.started).toEqual([]);
    expect(store.get(runSubmittingAtom)).toBe(false);
    // Nothing failed: Issues is not opened.
    expect(store.get(openPanelsAtom)).not.toContain('issues');
    // The progress is not put back, and nothing ran.
    await vi.advanceTimersByTimeAsync(6_000);
    expect(progressShown()).toBe(false);

    done = true;
    await vi.advanceTimersByTimeAsync(2_000);
    expect(toasts()).toContainEqual([expect.any(String), 'success', 'Tools installed']);
  });

  it('ends at Stop', async () => {
    api.apiGet.mockImplementation(async () => status('running'));
    store.set(canvasRunScopeAtom, { workflow: wf('wf-a'), editorMode: false, cloudSources: new Map() });
    const h = host();
    const pressed = press(wf('wf-a'), h);
    await vi.advanceTimersByTimeAsync(3_000);
    expect(pressed.state.settled).toBe(false);
    // Stop is offered while the press waits, though no run exists yet.
    const stop = RUN_CONTROL_COMMANDS.find(command => command.id === 'run.stop');
    expect(stop?.enabled?.({ submittingRun: true, readOnlyViewer: false } as CommandContext)).toBe(true);
    await stopActiveRun();
    await vi.advanceTimersByTimeAsync(0);
    expect(pressed.state.settled).toBe(true);
    expect(pressed.state.started).toEqual([]);
    expect(h.submit).not.toHaveBeenCalled();
    expect(store.get(runSubmittingAtom)).toBe(false);
    expect(store.get(openPanelsAtom)).not.toContain('issues');
    // The install goes on; with no press waiting, Stop is not offered.
    expect(stop?.enabled?.({ submittingRun: false, readOnlyViewer: false } as CommandContext)).toBe(false);
  });
});
