// The steps of a cloud run's start, from the website's answer to the console,
// the run card and the run's status message.
import { act, render, screen } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { CloudRunSnapshot } from '../api/website';
import RunRow from '../components/layout/runs/RunRow';
import { NotificationPeek } from '../components/layout/status-island/NotificationFeed';
import { runFeedback, runToastId } from '../features/runFeedback/runFeedback';
import { createCloudRunPoller } from '../features/runs/pollCloudRun';
import { ownRunIdsAtom } from '../features/runs/runOwnership';
import { readStartup } from '../features/runs/runStartup';
import i18n, { setLanguage } from '../i18n';
import { appendLog, flushLogs, logsAtom, setLogs } from '../state/logs';
import { dismissAllNotifications, getNotificationsSnapshot, useNotifications } from '../state/notifications';
import { getRuns, setRuns, updateRun } from '../state/runs';
import type { RunRecord, RunStartupStep } from '../types';

const { getCloudRunForPolling, getRunEventPage } = vi.hoisted(() => ({ getCloudRunForPolling: vi.fn(), getRunEventPage: vi.fn() }));
vi.mock('../api/website', async importOriginal => ({
  ...await importOriginal<typeof import('../api/website')>(), getCloudRunForPolling, getRunEventPage,
  call: async () => ({ outputs: [] }),
}));

const store = getDefaultStore();
const START = Date.parse('2027-01-01T10:00:00Z');
const at = (seconds: number) => new Date(START + seconds * 1000).toISOString();
const ashburn = { provider: 'oci', region: 'us-ashburn-1' } as const;
const SEARCH: RunStartupStep[] = [
  { code: 'sent', at: at(1) }, { code: 'looking', at: at(3) }, { code: 'trying', at: at(9), ...ashburn },
];
const MACHINE: RunStartupStep[] = [
  { code: 'machine', at: at(110), seconds: 70, ...ashburn }, { code: 'image', at: at(112) },
  { code: 'image_ready', at: at(153), seconds: 41 }, { code: 'guard', at: at(154) }, { code: 'worker', at: at(160) },
];
const STARTED: RunStartupStep = { code: 'started', at: at(235), seconds: 195 };
const TEXT = `[${at(110)}] INFO: [start-up] Your machine is ready at Oracle Cloud, us-ashburn-1.\n[start-up] Loading the BioNodulo worker onto the machine.`;

function snapshot(patch: Partial<CloudRunSnapshot> = {}, steps?: RunStartupStep[]): CloudRunSnapshot {
  return {
    id: 'run-a', workflowId: 'wf', status: 'queued', logs: '', logsLength: 0, createdAt: at(0),
    workflowContext: { schemaVersion: 1, workflowName: 'Reads QC', executionNodeIds: ['first'] },
    errorMessage: null, completedAt: null, durationMs: null, creditsUsed: null, outputLocation: null,
    ...(steps ? { startup: { steps } } : {}), ...patch,
  };
}
function record(patch: Partial<RunRecord> = {}): RunRecord {
  return {
    run_id: 'run-a', workflow_id: 'wf', workflow_name: 'Reads QC', status: 'pending', execution_plan: ['first'], node_statuses: [],
    node_outputs: {}, previews: {}, artifacts: {}, start_time: at(0), options: { cloud: true }, ...patch,
  };
}

let pollers: { current: Map<string, () => void> };
function follow(): void {
  pollers = { current: new Map() };
  createCloudRunPoller({
    cloudRunPollers: pollers, cloudRunPollGeneration: { current: 0 }, setLogs, updateRun, addLog: appendLog, t: i18n.t, teamId: undefined,
  })('run-a');
}
const poll = async (ms: number) => { await act(async () => { await vi.advanceTimersByTimeAsync(ms); }); };
const answer = (...args: Parameters<typeof snapshot>) => { getCloudRunForPolling.mockResolvedValue(snapshot(...args)); };
const entries = () => { flushLogs(); return store.get(logsAtom); };
const lines = () => entries().map(entry => entry.message);

beforeEach(async () => {
  await setLanguage('en');
  vi.useFakeTimers();
  vi.setSystemTime(START + 10_000);
  vi.spyOn(document, 'hidden', 'get').mockReturnValue(false);
  getCloudRunForPolling.mockReset();
  getRunEventPage.mockReset().mockResolvedValue({ events: [] });
  setLogs([]);
  setRuns([record()]);
});
afterEach(async () => {
  for (const stop of pollers?.current.values() ?? []) stop();
  runFeedback.reset();
  dismissAllNotifications();
  setRuns([]);
  setLogs([]);
  store.set(ownRunIdsAtom, new Set<string>());
  vi.clearAllTimers();
  vi.restoreAllMocks();
  vi.useRealTimers();
  await setLanguage('en');
});

describe('the start of a cloud run in the console', () => {
  it('names each step once, at its own time, and skips the lines of the log text that say the same', async () => {
    answer({}, SEARCH);
    follow();
    await poll(0);
    expect(entries().map(entry => [entry.timestamp, entry.message])).toEqual([
      [at(1), 'Your run was sent to the cloud service.'],
      [at(3), 'Looking for a machine.'],
      [at(9), 'Trying Oracle Cloud, us-ashburn-1.'],
    ]);
    // No sentence of the editor's own about waiting, however long a step takes.
    await poll(90_000);
    expect(lines()).toHaveLength(3);

    answer({ logs: TEXT, logsLength: TEXT.length }, [...SEARCH, ...MACHINE]);
    await poll(10_000);
    expect(lines().slice(3)).toEqual([
      'Your machine is ready at Oracle Cloud, us-ashburn-1. It started 1 min 10 s ago.',
      'Loading the BioNodulo worker onto the machine.',
      'The worker is loaded (41 s).',
      'Checking that your run is sealed off from the machine and its network.',
      'Starting the worker.',
    ]);

    answer({ status: 'running', logs: 'cloud worker starting', logsLength: 900 }, [...SEARCH, ...MACHINE, STARTED]);
    await poll(10_000);
    expect(lines().filter(line => /has started\. |runner is up|worker starting/.test(line))).toHaveLength(3);
    expect(lines()).toContain('The run has started. The machine took 3 min 15 s to start.');
  });

  it('tells of a machine that was lost before the run started, and of the next one', async () => {
    answer({}, [
      ...SEARCH, ...MACHINE, { code: 'lost', at: at(1200) },
      { code: 'machine', at: at(1500), another: true, provider: 'aws', region: 'us-east-1' },
    ]);
    follow();
    await poll(0);
    expect(lines().slice(-2)).toEqual([
      'The machine was lost before it began to work. Looking for another one.', 'Another machine is ready at AWS, us-east-1.',
    ]);
  });

  it('does not say that the runner is up for a run that goes on and still looks for its machine', async () => {
    const continued: RunStartupStep[] = [...SEARCH, ...MACHINE, STARTED, { code: 'sent', at: at(3600) }];
    vi.setSystemTime(START + 3_620_000);
    getRunEventPage.mockResolvedValue({ events: [
      { seq: 1, type: 'node_start', payload: { node_id: 'first', node_type: 'input_file' }, createdAt: at(300) },
    ] });
    answer({ status: 'running' }, continued);
    follow();
    await poll(0);
    await poll(300_000);
    expect(lines().at(-1)).toBe('Your run was sent to the cloud service.');
    expect(lines().join('\n')).not.toContain('Cloud runner is up');
    answer({ status: 'running' }, [...continued, { code: 'started', at: at(3900), again: true }]);
    await poll(10_000);
    expect(lines().slice(-2)).toEqual(['The new machine goes on with the run.', 'Cloud runner is up — streaming live progress.']);
  });

  it.each([['behind', -180_000], ['ahead', 180_000]])('stands in order on a computer whose clock is %s', async (_name, off) => {
    vi.setSystemTime(START + 120_000 + off);
    answer({ startup: { steps: [...SEARCH, ...MACHINE.slice(0, 2)], now: at(120) } });
    follow();
    await poll(0);
    answer({
      status: 'running', logs: 'cloud worker starting', logsLength: 900, startup: { steps: [...SEARCH, ...MACHINE, STARTED], now: at(250) },
    });
    vi.setSystemTime(START + 240_000 + off);
    await poll(10_000);
    expect(lines().slice(-4)).toEqual([
      'Starting the worker.', 'The run has started. The machine took 3 min 15 s to start.',
      'Cloud runner is up — streaming live progress.', 'cloud worker starting',
    ]);
  });

  it('does not take text of a waiting run for the worker, and keeps the warning after ten minutes', async () => {
    answer({ logs: TEXT, logsLength: TEXT.length }, [...SEARCH, ...MACHINE]);
    follow();
    await poll(0);
    expect(lines().join('\n')).not.toContain('Cloud runner is up');
    expect(getRuns()[0].cloud_monitoring_warning).toBeUndefined();
    await poll(600_000);
    expect(getRuns()[0].cloud_monitoring_warning?.kind).toBe('startup-delayed');
    answer({ status: 'running', logs: 'cloud worker starting', logsLength: 900 }, [...SEARCH, ...MACHINE, STARTED]);
    await poll(10_000);
    expect(lines()).toContain('Cloud runner is up — streaming live progress.');
    expect(getRuns()[0].cloud_monitoring_warning).toBeUndefined();
  });

  it('tells all of it again after a reload, in Spanish, each step among the lines of its time', async () => {
    await setLanguage('es');
    vi.setSystemTime(START + 900_000);
    getRunEventPage.mockResolvedValue({ events: [
      { seq: 1, type: 'node_start', payload: { node_id: 'first', node_type: 'input_file' }, createdAt: at(300) },
      { seq: 2, type: 'log', payload: { lines: [{ ts: at(310), level: 'INFO', message: 'before the loss' }] }, createdAt: at(310) },
      { seq: 3, type: 'log', payload: { lines: [{ ts: at(700), level: 'INFO', message: 'after the loss' }] }, createdAt: at(700) },
    ] });
    answer({ status: 'running' }, [
      ...SEARCH, ...MACHINE, STARTED,
      { code: 'machine', at: at(600), seconds: 20, provider: 'aws', region: 'us-east-1', again: true }, { code: 'started', at: at(690), again: true },
    ]);
    follow();
    await poll(0);
    const cloud = entries().filter(entry => entry.node_id === 'cloud').map(entry => entry.message);
    expect(cloud.slice(0, 3)).toEqual([
      'Tu ejecución se envió al servicio en la nube.', 'Buscando una máquina.', 'Probando Oracle Cloud, us-ashburn-1.',
    ]);
    expect(cloud.slice(8)).toEqual([
      'La ejecución ha empezado. La máquina tardó 3 min 15 s en arrancar.',
      'El ejecutor en la nube está activo: mostrando el progreso en directo.', 'before the loss',
      'Una máquina nueva está lista en AWS, us-east-1. Arrancó hace 20 s.', 'La máquina nueva continúa la ejecución.', 'after the loss',
    ]);
  });

  it('says what is free and what is charged of a run whose search is free, in both languages', async () => {
    const paid = (steps: RunStartupStep[]) => ({ startup: { steps, chargedSeconds: 0 } });
    const charged = (step: RunStartupStep): RunStartupStep => ({ ...step, charged: true });
    const [machine, ...loading] = MACHINE;
    const steps: RunStartupStep[] = [
      ...SEARCH, { code: 'waiting', at: at(60) }, charged(machine), ...loading,
      { code: 'lost', at: at(200), charged: false }, charged({ ...machine, at: at(300), another: true }), charged({ ...STARTED, at: at(400) }),
      // Lost at work, and after Continue.
      { code: 'machine', at: at(500), again: true, charged: false }, { code: 'started', at: at(600), again: true, charged: false },
      { code: 'sent', at: at(700) }, charged({ code: 'machine', at: at(800), again: true }), charged({ code: 'started', at: at(1500), again: true, seconds: 700 }),
    ];
    const told = async () => {
      vi.setSystemTime(START + 1_600_000);
      answer({ status: 'running', ...paid(steps) });
      follow();
      await poll(0);
      const said = lines().filter(line => !/runner is up|ejecutor en la nube/.test(line));
      pollers.current.get('run-a')!();
      return said;
    };
    const english = await told();
    expect([...english.slice(0, 6), ...english.slice(9)]).toEqual([
      'Your run was sent to the cloud service.',
      'Looking for a machine. This is free.',
      'Trying Oracle Cloud, us-ashburn-1. Looking for a machine is free.',
      'No machine is available right now. Trying again. Looking for a machine is free.',
      'Your machine is ready at Oracle Cloud, us-ashburn-1. It started 1 min 10 s ago. Its start-up is charged from that moment on.',
      'Loading the BioNodulo worker onto the machine.',
      'The machine was lost before it began to work, so you pay nothing for it. Looking for another one.',
      'Another machine is ready at Oracle Cloud, us-ashburn-1. It started 1 min 10 s ago. Its start-up is charged from that moment on.',
      'The run has started. The machine took 3 min 15 s to start, which is charged.',
      'A new machine is ready. Its start-up is free.',
      'The new machine goes on with the run. The wait for it was free.',
      'Your run was sent to the cloud service.',
      'A new machine is ready. Its start-up is charged from that moment on.',
      'The new machine goes on with the run. The machine took 11 min 40 s to start, of which 10 minutes are charged. The wait for it was free.',
    ]);
    setLogs([]);
    await setLanguage('es');
    const spanish = await told();
    expect(spanish).toHaveLength(english.length);
    expect(spanish).toContain('Probando Oracle Cloud, us-ashburn-1. Buscar una máquina es gratis.');
    expect(spanish).toContain('La ejecución ha empezado. La máquina tardó 3 min 15 s en arrancar, y eso se cobra.');
  });

  it('calls a search free only when the website says that the run has that rule', () => {
    const search = (answered: Record<string, unknown>) => readStartup({ steps: SEARCH, ...answered })!.steps.map(({ charged }) => charged);
    expect(search({ chargedSeconds: 0 })).toEqual([undefined, false, false]);
    expect(search({})).toEqual([undefined, undefined, undefined]);
  });

  it('says what it said before when the website names no steps', async () => {
    answer();
    follow();
    await poll(0);
    await poll(30_000);
    expect(lines()).toEqual([
      'Cloud run accepted. Waiting for the first worker progress update; startup can take several minutes.',
      'Waiting for the first cloud worker progress update… (40s elapsed)',
    ]);
    expect(getRuns()[0].startup).toBeUndefined();
  });

  it('leaves out what this editor does not know', () => {
    expect(readStartup(undefined)).toBeUndefined();
    expect(readStartup({ steps: 'none' })).toBeUndefined();
    expect(readStartup({ steps: [null, { code: 'later', at: at(1) }, { code: 'sent', at: 'soon' }] })).toBeUndefined();
    expect(readStartup({ steps: [{ code: 'later', at: at(1) }, SEARCH[0]], waited: 'long', now: 'soon' })).toEqual({ steps: [SEARCH[0]] });
  });
});

describe('the present step of a waiting run', () => {
  function Peek() {
    const message = useNotifications().find(item => item.id === runToastId('run-a'));
    return message ? <NotificationPeek notification={message} onOpen={() => {}} /> : null;
  }

  it('stands in the status message with a running clock, above what the message says anyway, until the run starts', async () => {
    render(<Peek />);
    answer({}, SEARCH);
    runFeedback.onSubmitted('run-a', 'Reads QC', { message: 'Where you find it later.' });
    follow();
    // The message comes up between two polls.
    await poll(1_500);
    const message = () => document.querySelector('.island-peek-line')?.textContent;
    expect(message()).toBe('Trying Oracle Cloud, us-ashburn-1.0:02Where you find it later.');
    await poll(3_000);
    expect(message()).toContain('us-ashburn-1.0:05');
    // Every second a new number: a screen reader is told the step, not the clock.
    expect(screen.getByText('0:05')).toHaveAttribute('aria-hidden', 'true');
    answer({}, [...SEARCH, ...MACHINE.slice(0, 2)]);
    await poll(10_000);
    expect(message()).toContain('Loading the BioNodulo worker onto the machine.');

    answer({ status: 'running', logs: 'cloud worker starting' }, [...SEARCH, ...MACHINE, STARTED]);
    await poll(10_000);
    expect(message()).toBe('Where you find it later.');
    expect(screen.getByText(/Running Reads QC/)).toBeInTheDocument();
  });

  it('stays when the message is written again, and is no longer followed when the run is not', async () => {
    answer({}, SEARCH);
    runFeedback.onSubmitted('run-a', 'Reads QC', { message: 'Where you find it later.' });
    follow();
    await poll(1_500);
    // Another run ended: every waiting message is written again.
    act(() => runFeedback.onRunEvent('queue_finish', { run_id: 'run-b', status: 'completed' }));
    render(<Peek />);
    expect(screen.getByText('Trying Oracle Cloud, us-ashburn-1.')).toBeInTheDocument();
    for (const stop of pollers.current.values()) stop();
    act(() => runFeedback.onRunEvent('queue_finish', { run_id: 'run-c', status: 'completed' }));
    expect(getNotificationsSnapshot()[0].message).toBe('Where you find it later.');
  });
});

describe('the run card', () => {
  const card = (run: RunRecord, locale = 'en') => render(
    <RunRow run={run} expanded={false} onToggle={() => {}} actions={{}} outputFolder={false} t={i18n.t} locale={locale} />,
  ).container;

  it('shows the present step with its clock while the run waits, and only then', () => {
    vi.setSystemTime(START + 51_000);
    const waiting = card(record({ startup: { steps: SEARCH } }));
    expect(waiting.querySelector('.run-startup-step')).toHaveTextContent('Trying Oracle Cloud, us-ashburn-1.0:42');
    expect(card(record({ status: 'running', startup: { steps: [...SEARCH, STARTED] } })).querySelector('.run-startup-step')).toBeNull();
    expect(card(record({ status: 'cancelled', startup: { steps: SEARCH } })).querySelector('.run-startup-step')).toBeNull();
    expect(card(record()).querySelector('.run-startup-step')).toBeNull();
  });

  it('shows it for a running run too that goes on and has no machine yet', () => {
    vi.setSystemTime(START + 51_000);
    const going = card(record({ status: 'running', startup: { steps: [STARTED, { code: 'sent', at: at(40) }] } }));
    expect(going.querySelector('.run-startup-step')).toHaveTextContent('Your run was sent to the cloud service.0:11');
  });

  it.each([-180_000, 180_000])('runs its clock from the step, with the clock of the computer %i ms off', off => {
    vi.setSystemTime(START + 51_000 + off);
    const startup = readStartup({ steps: SEARCH, now: at(51) });
    expect(card(record({ startup })).querySelector('.run-startup-step')).toHaveTextContent('us-ashburn-1.0:42');
  });

  it('tells the start from the work once the run ended, when the time of the start is known', async () => {
    const ended = (steps?: RunStartupStep[], waited?: number) => record({
      status: 'completed', duration_ms: 420_000, end_time: at(655), ...(steps ? { startup: { steps, waited } } : {}),
    });
    const text = (run: RunRecord) => card(run, i18n.language).querySelector('.run-row-duration')?.textContent;
    // A number stays with its unit, also where the line is short.
    expect(text(ended([...SEARCH, STARTED]))).toBe('Start-up 3\u00a0min\u00a015\u00a0s, work 7\u00a0min\u00a000\u00a0s');
    const duration = (run: RunRecord) => text(run)?.replace(/\u00a0/g, ' ');
    expect(duration(ended([...SEARCH, STARTED]))).toBe('Start-up 3 min 15 s, work 7 min 00 s');
    expect(duration(ended([...SEARCH, { code: 'started', at: at(235) }]))).toBe('7 min 00 s');
    expect(duration(ended())).toBe('7 min 00 s');
    // A wait is none of the work, also when no second machine ever reported.
    expect(duration(ended([...SEARCH, STARTED], 120))).toBe('Start-up 3 min 15 s, work 5 min 00 s, waiting 2 min 00 s');
    // Continue after 28 days: the run's duration ends at 24.8.
    const day = 86_400;
    expect(duration({ ...ended([...SEARCH, STARTED], 28 * day), duration_ms: 2_147_483_647, end_time: at(235 + 28 * day + 600) }))
      .toMatch(/^Start-up 3 min 15 s, work 10 min 00 s, waiting /);
    await setLanguage('es');
    expect(duration(ended([...SEARCH, STARTED]))).toBe('Arranque 3 min 15 s, trabajo 7 min 00 s');
    expect(duration(ended([...SEARCH, STARTED], 120))).toBe('Arranque 3 min 15 s, trabajo 5 min 00 s, espera 2 min 00 s');
  });
});
