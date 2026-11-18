import { act, fireEvent, render, screen } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import RunButton from '../components/layout/RunButton';
import { CONFIRM_STOP_AFTER_MS } from '../commands/definitions/runControl';
import { setLanguage } from '../i18n';
import { runSubmittingAtom } from '../state/runAtoms';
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
  id: 'wf-test', version: '2.0', app: 'bionodulo', name: 'RNA-seq QC', description: '', groups: [], edges: [],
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
    mocks.apiPost.mockReset().mockResolvedValue({});
    mocks.confirmDialog.mockReset().mockResolvedValue(true);
  });

  afterEach(() => {
    commands.dispose();
    setRuns([]);
    store.set(runSubmittingAtom, false);
    store.set(canvasRunScopeAtom, { workflow: null, editorMode: false, cloudSources: new Map() });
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
    expect(mocks.apiPost).not.toHaveBeenCalled();
    expect(main()).toHaveTextContent(/^Stop$/);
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
    expect(main()).toHaveAccessibleName('Run workflow. 2 issues may stop this run (Ctrl+Enter)');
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
