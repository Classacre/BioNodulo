import { act, fireEvent, render, screen } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import RunButton from '../components/layout/RunButton';
import { CONFIRM_STOP_AFTER_MS } from '../commands/definitions/runControl';
import { executeCommand } from '../commands/registry';
import { runFeedback } from '../features/runFeedback/runFeedback';
import { ownRunIdsAtom } from '../features/runs/runOwnership';
import { setLanguage } from '../i18n';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
import * as runSubmission from '../features/runs/runSubmission';
import { environmentInstallAtom } from '../hooks/workflow/useDependencyInstall';
import { runQuestionOpenAtom, runSubmittingAtom } from '../state/runAtoms';
import { canvasRunScopeAtom, getRuns, setRuns } from '../state/runs';
import type { NodeStatus, RunRecord, Workflow } from '../types';
import { installTestCommands, type TestCommands } from './helpers/commands';

const mocks = vi.hoisted(() => ({
  apiPost: vi.fn(),
  confirmDialog: vi.fn(),
}));
vi.mock('../api/client', async importOriginal => ({
  ...await importOriginal<typeof import('../api/client')>(),
  apiPost: mocks.apiPost,
}));
vi.mock('../state/dialogs', async importOriginal => ({
  ...await importOriginal<typeof import('../state/dialogs')>(),
  confirmDialog: mocks.confirmDialog,
}));

const store = getDefaultStore();

const workflow: Workflow = {
  id: 'wf-test', version: '2.0', app: 'bionodulo', name: 'RNA-seq QC', description: '', edges: [],
  nodes: ['reads', 'qc', 'align', 'report'].map(id => ({ id, type: id, position: [0, 0] as [number, number], params: {}, ui: { title: id === 'align' ? 'Align' : id } })),
};

function activeRun(patch: Partial<RunRecord> = {}): RunRecord {
  return {
    run_id: 'r1', workflow_id: 'wf-test', workflow_name: 'RNA-seq QC', status: 'running',
    execution_plan: ['reads', 'qc', 'align', 'report'],
    node_statuses: [
      { node_id: 'reads', status: 'completed' }, { node_id: 'qc', status: 'cached' }, { node_id: 'align', status: 'running' },
    ] satisfies NodeStatus[],
    node_outputs: {}, previews: {}, artifacts: {}, start_time: new Date().toISOString(), ...patch,
  };
}

const main = () => document.querySelector('button.run-split-main') as HTMLButtonElement;

describe('RunButton', () => {
  let commands: TestCommands;

  beforeEach(async () => {
    await setLanguage('en');
    commands = installTestCommands();
    store.set(canvasRunScopeAtom, { workflow, editorMode: false, cloudSources: new Map() });
    // The runs these tests start are this person's; a teammate's is named so.
    store.set(ownRunIdsAtom, new Set(['r1', 'r2', 'r3', 'other']));
    mocks.apiPost.mockReset().mockResolvedValue({});
    mocks.confirmDialog.mockReset().mockResolvedValue(true);
  });

  afterEach(() => {
    commands.dispose();
    setRuns([]);
    store.set(runSubmittingAtom, false);
    store.set(runQuestionOpenAtom, false);
    store.set(canvasRunScopeAtom, { workflow: null, editorMode: false, cloudSources: new Map() });
    store.set(ownRunIdsAtom, new Set<string>());
  });

  it('runs the workflow when idle', () => {
    render(<RunButton menuItems={[]} menuTitle="Run options" />);
    expect(main()).toHaveAccessibleName('Run workflow (Ctrl+Enter)');
    expect(main()).toHaveTextContent(/^Run$/);
    expect(main()).toBeEnabled();
    expect(main().closest('.run-split-button')).toHaveAttribute('data-state', 'idle');
    fireEvent.click(main());
    expect(commands.services.runWorkflow).toHaveBeenCalledOnce();
  });

  it('says how many runs a press starts when it is more than one, and keeps one width with Stop', () => {
    const { rerender } = render(<RunButton menuItems={[]} menuTitle="Run options" runCount={3} />);
    expect(main()).toHaveTextContent(/^Run ×3$/);
    expect(main()).toHaveAccessibleName('Run workflow 3 times (Ctrl+Enter)');
    act(() => setRuns([activeRun()]));
    expect(main()).toHaveTextContent(/^Stop$/);
    expect(main().querySelector<HTMLElement>('.run-split-label')?.dataset.sizer).toBe('Run ×3');
    act(() => setRuns([]));
    rerender(<RunButton menuItems={[]} menuTitle="Run options" runCount={1} />);
    expect(main()).toHaveTextContent(/^Run$/);
  });

  it('waits, disabled, while the run request is out', () => {
    render(<RunButton menuItems={[]} menuTitle="Run options" />);
    act(() => {
      store.set(runSubmittingAtom, true);
      commands.setContext({ submittingRun: true });
    });
    expect(main()).toBeDisabled();
    expect(main()).toHaveAccessibleName('Sending the run...');
    expect(main()).toHaveTextContent(/^Run$/);
    expect(main().querySelector('svg.spin')).not.toBeNull();
    expect(main().closest('.run-split-button')).toHaveAttribute('data-state', 'submitting');

    // A question of the press is open (which tools to install): nothing is being sent, nothing spins.
    act(() => store.set(runQuestionOpenAtom, true));
    expect(main()).toBeDisabled();
    expect(main().querySelector('svg.spin')).toBeNull();
    act(() => store.set(runQuestionOpenAtom, false));
    expect(main().querySelector('svg.spin')).not.toBeNull();
  });

  it('offers Stop while a press waits for the tools of its workflow to be installed', async () => {
    render(<RunButton menuItems={[]} menuTitle="Run options" />);
    act(() => {
      store.set(runSubmittingAtom, true);
      commands.setContext({ submittingRun: true });
      store.set(environmentInstallAtom, { workflowId: 'wf-test', status: null });
    });
    expect(main()).toBeEnabled();
    expect(main()).toHaveTextContent(/^Stop$/);
    expect(main()).toHaveAccessibleName('Waiting for its tools to be installed. Click to stop. (Ctrl+Alt+Enter)');
    expect(main().closest('.run-split-button')).toHaveClass('is-running');
    const halt = vi.spyOn(runSubmission, 'haltSubmission');
    try {
      fireEvent.click(main());
      await vi.waitFor(() => expect(halt).toHaveBeenCalledWith('wf-test'));
    } finally {
      halt.mockRestore();
      act(() => store.set(environmentInstallAtom, null));
    }
    // The install of another workflow is not this press's: the button only waits.
    act(() => store.set(environmentInstallAtom, { workflowId: 'wf-other', status: null }));
    expect(main()).toBeDisabled();
    expect(main()).toHaveAccessibleName('Sending the run...');
    act(() => store.set(environmentInstallAtom, null));
  });

  it('draws the chevron as a plain button while Run cannot be pressed', () => {
    const toggle = () => screen.getByRole('button', { name: 'Run options' });
    const view = render(<RunButton menuItems={[]} menuTitle="Run options" />);
    expect(toggle()).toHaveClass('btn-primary');
    view.unmount();
    // An empty canvas: nothing to run.
    commands.services.getActiveWorkflow.mockReturnValue({ ...workflow, nodes: [] });
    render(<RunButton menuItems={[]} menuTitle="Run options" />);
    expect(main()).toBeDisabled();
    expect(toggle()).not.toHaveClass('btn-primary');
    // Its menu still opens.
    expect(toggle()).toBeEnabled();
  });

  it('is Stop with the progress while the open workflow has a run, and Run again when it ends', () => {
    render(<RunButton menuItems={[]} menuTitle="Run options" />);
    act(() => setRuns([activeRun()]));

    expect(main()).toHaveTextContent(/^Stop$/);
    expect(main()).toBeEnabled();
    expect(main()).toHaveAccessibleName('Running 3 of 4 · Align. Click to stop. (Ctrl+Alt+Enter)');
    expect(main()).toHaveAttribute('title', 'Running 3 of 4 · Align. Click to stop. (Ctrl+Alt+Enter)');
    expect(main().closest('.run-split-button')).toHaveClass('is-running');
    const bar = main().querySelector('.run-progress');
    expect(bar).not.toHaveClass('is-indeterminate');
    expect((bar?.firstElementChild as HTMLElement).style.width).toBe('50%');

    // A submission ending does not end the run: the button follows the run.
    act(() => store.set(runSubmittingAtom, false));
    expect(main()).toHaveTextContent(/^Stop$/);

    act(() => setRuns([activeRun({ status: 'completed' })]));
    expect(main()).toHaveTextContent(/^Run$/);
    expect(main().querySelector('.run-progress')).toBeNull();
  });

  it('moves a stripe while the plan is unknown, and waits while the run is queued', () => {
    render(<RunButton menuItems={[]} menuTitle="Run options" />);
    act(() => setRuns([activeRun({ execution_plan: [], node_statuses: [] })]));
    expect(main().querySelector('.run-progress')).toHaveClass('is-indeterminate');
    expect(main()).toHaveAccessibleName('Running. Click to stop. (Ctrl+Alt+Enter)');

    act(() => setRuns([activeRun({ status: 'pending', node_statuses: [] })]));
    expect(main()).toHaveAccessibleName('Waiting to start. Click to stop. (Ctrl+Alt+Enter)');
  });

  it('says how many more steps are running beside the one it names', () => {
    render(<RunButton menuItems={[]} menuTitle="Run options" />);
    act(() => setRuns([activeRun({
      node_statuses: [
        { node_id: 'reads', status: 'completed' }, { node_id: 'qc', status: 'running' },
        { node_id: 'align', status: 'running' }, { node_id: 'report', status: 'running' },
      ],
    })]));
    expect(main()).toHaveAccessibleName('Running 2 of 4 · qc +2. Click to stop. (Ctrl+Alt+Enter)');
  });

  it('ignores the runs of other tabs', () => {
    render(<RunButton menuItems={[]} menuTitle="Run options" />);
    act(() => setRuns([activeRun({ workflow_id: 'wf-other' })]));
    expect(main()).toHaveTextContent(/^Run$/);
  });

  it('stops the run on a click through run.stop, without asking for a young run', async () => {
    render(<RunButton menuItems={[]} menuTitle="Run options" />);
    act(() => setRuns([activeRun()]));

    await act(async () => { fireEvent.click(main()); });

    expect(mocks.confirmDialog).not.toHaveBeenCalled();
    expect(mocks.apiPost).toHaveBeenCalledExactlyOnceWith('/api/queue/r1/cancel');
    expect(getRuns()[0].status).toBe('cancelled');
    expect(commands.services.runWorkflow).not.toHaveBeenCalled();
    expect(main()).toHaveTextContent(/^Run$/);
  });

  it('asks before stopping a run that has been going for over a minute', async () => {
    render(<RunButton menuItems={[]} menuTitle="Run options" />);
    const started = new Date(Date.now() - CONFIRM_STOP_AFTER_MS - 5_000).toISOString();
    act(() => setRuns([activeRun({ start_time: started })]));
    mocks.confirmDialog.mockResolvedValue(false);

    await act(async () => { fireEvent.click(main()); });

    expect(mocks.confirmDialog).toHaveBeenCalledOnce();
    // One run: the question names it.
    expect(mocks.confirmDialog.mock.calls[0][0]).toMatchObject({ title: 'Cancel run?', message: 'Cancel RNA-seq QC?' });
    expect(mocks.apiPost).not.toHaveBeenCalled();
    expect(main()).toHaveTextContent(/^Stop$/);
  });

  describe('with runs queued behind the running one', () => {
    const batch = (patch: Partial<RunRecord> = {}) => [
      activeRun({ run_id: 'r3', status: 'pending', node_statuses: [] }),
      activeRun({ run_id: 'r2', status: 'pending', node_statuses: [] }),
      activeRun({ run_id: 'r1', ...patch }),
      activeRun({ run_id: 'other', workflow_id: 'wf-other', status: 'pending', node_statuses: [] }),
    ];
    const cancelled = () => mocks.apiPost.mock.calls.map(([path]) => path);

    it('names the queued runs in the tooltip', () => {
      render(<RunButton menuItems={[]} menuTitle="Run options" />);
      act(() => setRuns(batch()));
      expect(main()).toHaveAccessibleName('Running 3 of 4 · Align · 2 queued. Click to stop. (Ctrl+Alt+Enter)');
    });

    it('names runs of the batch that go side by side apart from the queued ones', () => {
      render(<RunButton menuItems={[]} menuTitle="Run options" />);
      act(() => setRuns([activeRun({ run_id: 'r3', status: 'pending', node_statuses: [] }), activeRun({ run_id: 'r2' }), activeRun({ run_id: 'r1' })]));
      expect(main()).toHaveAccessibleName('Running 3 of 4 · Align · 1 more running · 1 queued. Click to stop. (Ctrl+Alt+Enter)');
    });

    it('stops the queued runs first, then the running one, and leaves other workflows alone', async () => {
      render(<RunButton menuItems={[]} menuTitle="Run options" />);
      act(() => setRuns(batch()));

      await act(async () => { fireEvent.click(main()); });

      expect(mocks.confirmDialog).not.toHaveBeenCalled();
      expect(cancelled()).toEqual(['/api/queue/r3/cancel', '/api/queue/r2/cancel', '/api/queue/r1/cancel']);
      expect(getRuns().map(run => [run.run_id, run.status])).toEqual([
        ['r3', 'cancelled'], ['r2', 'cancelled'], ['r1', 'cancelled'], ['other', 'pending'],
      ]);
      expect(main()).toHaveTextContent(/^Run$/);
    });

    it('says once how many runs Stop cancelled', async () => {
      runFeedback.reset();
      dismissAllNotifications();
      render(<RunButton menuItems={[]} menuTitle="Run options" />);
      act(() => setRuns(batch()));

      await act(async () => { fireEvent.click(main()); });

      expect(getNotificationsSnapshot().map(item => [item.title, item.message])).toEqual([['3 runs cancelled', 'RNA-seq QC']]);
    });

    it('asks once before stopping a long run, and cancels nothing when declined', async () => {
      render(<RunButton menuItems={[]} menuTitle="Run options" />);
      const started = new Date(Date.now() - CONFIRM_STOP_AFTER_MS - 5_000).toISOString();
      act(() => setRuns(batch({ start_time: started })));
      mocks.confirmDialog.mockResolvedValue(false);

      await act(async () => { fireEvent.click(main()); });

      expect(mocks.confirmDialog).toHaveBeenCalledOnce();
      // The question names every run it stops, not only the one that has been going long.
      expect(mocks.confirmDialog.mock.calls[0][0]).toMatchObject({
        title: 'Cancel runs?', message: 'Cancel all 3 runs of RNA-seq QC?',
      });
      expect(mocks.apiPost).not.toHaveBeenCalled();
      expect(getRuns().filter(run => run.status === 'pending').map(run => run.run_id)).toEqual(['r3', 'r2', 'other']);
      expect(main()).toHaveTextContent(/^Stop$/);

      mocks.confirmDialog.mockResolvedValue(true);
      await act(async () => { fireEvent.click(main()); });
      expect(mocks.confirmDialog).toHaveBeenCalledTimes(2);
      expect(cancelled()).toEqual(['/api/queue/r3/cancel', '/api/queue/r2/cancel', '/api/queue/r1/cancel']);
    });
  });

  describe('with a run of the open workflow that a teammate started', () => {
    const teammate = (patch: Partial<RunRecord> = {}) => activeRun({ run_id: 'teammate', ...patch });
    const cancelled = () => mocks.apiPost.mock.calls.map(([path]) => path);

    it('stays Run while only their run goes, and run.stop cancels nothing', async () => {
      render(<RunButton menuItems={[]} menuTitle="Run options" />);
      act(() => setRuns([teammate(), teammate({ run_id: 'teammate-queued', status: 'pending', node_statuses: [] })]));

      expect(main()).toHaveTextContent(/^Run$/);
      expect(main()).toHaveAccessibleName('Run workflow (Ctrl+Enter)');
      expect(main().querySelector('.run-progress')).toBeNull();
      // The command refuses: there is no run of this person's to stop.
      await act(async () => { await expect(executeCommand('run.stop')).resolves.toBe(false); });
      fireEvent.click(main());

      expect(mocks.apiPost).not.toHaveBeenCalled();
      expect(getRuns().map(run => run.status)).toEqual(['running', 'pending']);
      expect(commands.services.runWorkflow).toHaveBeenCalledOnce();
    });

    it('stops my running run and my two queued runs, and leaves theirs going', async () => {
      render(<RunButton menuItems={[]} menuTitle="Run options" />);
      act(() => setRuns([
        activeRun({ run_id: 'r3', status: 'pending', node_statuses: [] }),
        teammate(),
        activeRun({ run_id: 'r2', status: 'pending', node_statuses: [] }),
        activeRun({ run_id: 'r1' }),
      ]));
      // Their run is not counted among the runs Stop stops.
      expect(main()).toHaveAccessibleName('Running 3 of 4 · Align · 2 queued. Click to stop. (Ctrl+Alt+Enter)');

      await act(async () => { fireEvent.click(main()); });

      expect(cancelled()).toEqual(['/api/queue/r3/cancel', '/api/queue/r2/cancel', '/api/queue/r1/cancel']);
      expect(getRuns().map(run => [run.run_id, run.status])).toEqual([
        ['r3', 'cancelled'], ['teammate', 'running'], ['r2', 'cancelled'], ['r1', 'cancelled'],
      ]);
      expect(main()).toHaveTextContent(/^Run$/);
    });
  });

  it('cannot stop a run for a view-only guest', () => {
    render(<RunButton menuItems={[]} menuTitle="Run options" />);
    act(() => {
      setRuns([activeRun()]);
      commands.setContext({ readOnlyViewer: true });
    });
    expect(main()).toBeDisabled();
  });

  it('shows a warning mark and the count when something would stop the run', () => {
    render(<RunButton menuItems={[]} menuTitle="Run options" blockedCount={2} />);
    expect(main().querySelector('.run-blocked-mark')).toHaveTextContent('2');
    expect(main()).toHaveAccessibleName('Run workflow. 2 issues block this run (Ctrl+Enter)');
    expect(main()).toBeEnabled();
    // While a run goes the button is Stop, whatever the next run would meet.
    act(() => setRuns([activeRun()]));
    expect(main().querySelector('.run-blocked-mark')).toBeNull();
  });

  it('names a mode that changes what Run does in a chip that opens the run menu', () => {
    const onClick = vi.fn();
    render(<RunButton menuItems={[{ key: 'x', label: 'Something', onClick }]} menuTitle="Run options" modes={['Dry run']} />);
    const chip = screen.getByTitle('Dry run is on. Click to change it.');
    expect(chip).toHaveTextContent('Dry run');
    expect(chip).toHaveAttribute('aria-haspopup', 'menu');
    fireEvent.click(chip);
    fireEvent.click(screen.getByRole('menuitem', { name: 'Something' }));
    expect(onClick).toHaveBeenCalledOnce();
    // The chip does not hide the label of the button beside it.
    expect(main()).toHaveTextContent(/^Run$/);
  });
});
