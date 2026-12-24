import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '../api/client';
import { CloudRunSubmissionError } from '../api/website';
import type { RunOptions } from '../api/runs';
import { runFeedback } from '../features/runFeedback/runFeedback';
import { ownRunIdsAtom, isOwnRunId } from '../features/runs/runOwnership';
import {
  claimRun,
  haltSubmission,
  submitWorkflowRun,
  workflowExecutionPlan,
  type RunRequest,
  type RunSubmissionHost,
} from '../features/runs/runSubmission';
import { setLanguage } from '../i18n';
import { setSetting } from '../settings/store';
import { consoleOpenAtom } from '../state/layoutAtoms';
import { flushLogs, logsAtom, setLogs } from '../state/logs';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
import { activeModalAtom, type ModalArgs } from '../features/modals/modalRegistry';
import { runSubmittingAtom } from '../state/runAtoms';
import { getRuns, setRuns } from '../state/runs';
import type { RunRecord, Workflow } from '../types';

const mocks = vi.hoisted(() => ({
  apiPost: vi.fn(), promptDialog: vi.fn(), confirmDialog: vi.fn(),
  localFileSize: vi.fn(), uploadWorkspaceFileToCloud: vi.fn(), verifyCloudUploads: vi.fn(),
}));
vi.mock('../api/client', async importOriginal => ({
  ...await importOriginal<typeof import('../api/client')>(),
  apiPost: mocks.apiPost,
}));
vi.mock('../api/cloudFiles', async importOriginal => ({
  ...await importOriginal<typeof import('../api/cloudFiles')>(),
  localFileSize: mocks.localFileSize,
  uploadWorkspaceFileToCloud: mocks.uploadWorkspaceFileToCloud,
}));
vi.mock('../api/cloudFileList', async importOriginal => ({
  ...await importOriginal<typeof import('../api/cloudFileList')>(),
  verifyCloudUploads: mocks.verifyCloudUploads,
}));
vi.mock('../state/dialogs', async importOriginal => ({
  ...await importOriginal<typeof import('../state/dialogs')>(),
  promptDialog: mocks.promptDialog,
  confirmDialog: mocks.confirmDialog,
}));

const store = getDefaultStore();

const workflow: Workflow = {
  id: 'wf-open', version: '2.0', app: 'bionodulo', name: 'RNA-seq QC', description: '', edges: [], outputs: {},
  nodes: [
    { id: 'reads_00000001', type: 'input_file', position: [0, 0], params: { file: 'reads.fq' } },
    { id: 'qc_00000002', type: 'fastqc', position: [200, 0], params: {} },
    { id: 'note_00000003', type: 'note', position: [0, 200], params: {} },
  ],
};

function host(patch: Partial<RunSubmissionHost> = {}) {
  let count = 0;
  const submit = vi.fn(async (wf: Workflow, options: RunOptions): Promise<RunRecord> => {
    count += 1;
    return { run_id: `run-${count}`, status: 'pending', workflow_name: options.name } as RunRecord;
  });
  const cloudRuns = { poll: vi.fn(), rememberSource: vi.fn(), reconcileSubmission: vi.fn() };
  const value: RunSubmissionHost = {
    editorMode: false,
    objectInfo: {},
    validate: vi.fn(async () => ({ valid: true, errors: [] })),
    resolve: vi.fn(async () => ({ execution_ready: true } as never)),
    submit,
    cloudRuns,
    ...patch,
  };
  return value as RunSubmissionHost & { submit: typeof submit; cloudRuns: typeof cloudRuns };
}

const run = (request: Partial<RunRequest>, h: RunSubmissionHost) => submitWorkflowRun({ workflow, mode: 'local', ...request }, h);
const toasts = () => getNotificationsSnapshot().map(item => [item.tone, item.title]);
const logLines = () => { flushLogs(); return store.get(logsAtom); };

beforeEach(async () => {
  await setLanguage('en');
  mocks.apiPost.mockReset().mockResolvedValue({});
  mocks.promptDialog.mockReset().mockResolvedValue('');
  mocks.confirmDialog.mockReset().mockResolvedValue(true);
  mocks.localFileSize.mockReset().mockResolvedValue(1024);
  mocks.uploadWorkspaceFileToCloud.mockReset().mockResolvedValue('uploads/reads.fq');
  mocks.verifyCloudUploads.mockReset().mockResolvedValue(new Set());
  setSetting('bionodulo.cacheEnabled', true);
});

afterEach(() => {
  runFeedback.reset();
  dismissAllNotifications();
  setRuns([]);
  setLogs([]);
  store.set(ownRunIdsAtom, new Set<string>());
  store.set(consoleOpenAtom, false);
});

describe('Run', () => {
  it('queues the batch as runs of this person, each named and planned from the open workflow', async () => {
    const h = host();
    setSetting('bionodulo.cacheEnabled', false);

    await run({ batch: 3, dryRun: false }, h);

    expect(h.submit).toHaveBeenCalledTimes(3);
    expect(h.submit.mock.calls.map(([, options]) => options.name)).toEqual(['RNA-seq QC (1/3)', 'RNA-seq QC (2/3)', 'RNA-seq QC (3/3)']);
    expect(h.submit.mock.calls[0][1]).toMatchObject({ no_cache: true, dry_run: false, parameters: {} });
    expect(h.submit.mock.calls[0][1]).not.toHaveProperty('forceCloud');
    const runs = getRuns();
    expect(runs.map(item => item.run_id)).toEqual(['run-3', 'run-2', 'run-1']);
    expect(runs[2]).toMatchObject({
      workflow_id: 'wf-open', status: 'pending', workflow_name: 'RNA-seq QC (1/3)',
      execution_plan: ['reads_00000001', 'qc_00000002'],
    });
    expect(Object.keys(runs[2].node_params_hash ?? {})).toEqual(['reads_00000001', 'qc_00000002', 'note_00000003']);
    expect(['run-1', 'run-2', 'run-3'].every(isOwnRunId)).toBe(true);
    expect(runFeedback.phaseOf('run-1')).toBe('queued');
    // Nothing is said at submit; the run's own messages follow its events.
    expect(toasts()).toEqual([]);
    expect(store.get(runSubmittingAtom)).toBe(false);
  });

  it('stops at a workflow the engine cannot run, with the first reason the engine gave', async () => {
    const h = host({ validate: vi.fn(async () => ({ valid: false, errors: ['Cycle detected: a -> b -> a', 'second'] })) });

    await run({}, h);

    expect(h.submit).not.toHaveBeenCalled();
    const [message] = getNotificationsSnapshot();
    expect(message).toMatchObject({ tone: 'error', title: 'Validation failed (2)', message: 'Cycle detected: a -> b -> a', actions: [] });
    expect(store.get(consoleOpenAtom)).toBe(false);
    expect(store.get(runSubmittingAtom)).toBe(false);
  });

  it('asks about the tools this computer lacks, and sends nothing when the person cancels', async () => {
    const h = host({
      resolve: vi.fn(async () => ({
        execution_ready: false, env_ready: false, has_issues: true, installable: true, env_id: 'env-1',
        missing_nodes: [], missing_packages: [], missing_r_packages: [], required_packages: [], errors: [],
        missing_executables: [{ name: 'samtools', conda_package: 'samtools', node_types: ['fastqc'], message: '' }],
      } as never)),
    });

    const pressed = run({}, h);
    await vi.waitFor(() => expect(store.get(activeModalAtom)?.id).toBe('missingTools'));
    const question = store.get(activeModalAtom)?.args as ModalArgs['missingTools'];
    expect(question).toMatchObject({ tools: ['samtools'], installable: true });
    question.onChoice('cancel');
    await pressed;

    expect(h.submit).not.toHaveBeenCalled();
    expect(store.get(runSubmittingAtom)).toBe(false);
  });

  it('submits nothing when the person cancels the parameter prompt', async () => {
    const h = host();
    const parameterised = { ...workflow, parameters: [{ name: 'sample', type: 'string' }] } as Workflow;
    mocks.promptDialog.mockResolvedValue(null);

    await submitWorkflowRun({ workflow: parameterised, mode: 'local' }, h);

    expect(h.submit).not.toHaveBeenCalled();
    expect(h.resolve).not.toHaveBeenCalled();
  });

  it('logs the plan of a dry run and queues nothing', async () => {
    const h = host({
      submit: vi.fn(async () => ({
        run_id: 'plan', status: 'dry_run', execution_order: ['reads_00000001', 'qc_00000002'],
        nodes: [{ node_id: 'reads_00000001', cache: { hit: true } }, { node_id: 'qc_00000002' }],
      } as unknown as RunRecord)),
    });

    await run({ batch: 4, dryRun: true }, h);

    expect(h.submit).toHaveBeenCalledOnce();
    expect(getRuns()).toEqual([]);
    expect(logLines().map(line => line.message)).toEqual(['Dry run preview: 2 nodes planned']);
    expect(toasts()).toEqual([['info', 'Dry run: 1 node would run, 1 from cache']]);
  });

  describe('of a workflow whose tools are not installed', () => {
    const refused = (nodeId: string, displayName: string) => ({
      node_id: nodeId, display_name: displayName, cache: { hit: false }, environment_missing: `${nodeId} is stopped`,
    });
    const dryRun = (nodes: unknown[]) => host({
      submit: vi.fn(async () => ({
        run_id: 'plan', status: 'dry_run', execution_order: ['reads_00000001', 'qc_00000002'], nodes,
      } as unknown as RunRecord)),
    });
    const moduleLoads = vi.fn();

    beforeEach(() => { moduleLoads.mockReset(); });
    afterEach(() => { vi.doUnmock('../features/runs/dryRunStops'); });

    it('names the steps a dry run says the run would stop at, in the message and in the console', async () => {
      await run({ dryRun: true }, dryRun([
        refused('a', 'BWA'), refused('b', 'Sort'), refused('c', 'Index'), refused('d', 'Call'),
      ]));

      const [message, ...others] = getNotificationsSnapshot();
      expect(others).toEqual([]);
      expect(message).toMatchObject({ tone: 'warning', title: 'Dry run: 4 nodes would run, 0 from cache' });
      expect(message.message).toMatch(/stops at these 4 steps if they start a tool: BWA, Sort, Index, \+1 more\. The tools/);
      const lines = logLines();
      expect(lines.map(line => line.level)).toEqual(['info', 'warn']);
      expect(lines[1]).toMatchObject({ run_id: 'plan', node_id: 'engine' });
      expect(lines[1].message).toMatch(/: BWA, Sort, Index, Call\. The tools/);
      expect(JSON.parse(lines[1].detail ?? '')).toMatchObject({ a: 'a is stopped', d: 'd is stopped' });
    });

    it('does not load the part that names them when there are none', async () => {
      vi.doMock('../features/runs/dryRunStops', () => { moduleLoads(); return { reportDryRunStops: () => 'loaded' }; });

      await run({ dryRun: true }, dryRun([{ node_id: 'a', cache: { hit: false } }]));

      expect(moduleLoads).not.toHaveBeenCalled();
      expect(toasts()).toEqual([['info', 'Dry run: 1 node would run, 0 from cache']]);
      expect(getNotificationsSnapshot()[0].message).toBeUndefined();
    });

    it('still reports the dry run when that part cannot be loaded', async () => {
      vi.doMock('../features/runs/dryRunStops', () => {
        moduleLoads();
        throw new TypeError('Failed to fetch dynamically imported module');
      });

      await run({ dryRun: true }, dryRun([refused('a', 'BWA'), refused('b', 'Sort')]));

      expect(moduleLoads).toHaveBeenCalled();
      expect(toasts()).toEqual([['info', 'Dry run: 2 nodes would run, 0 from cache']]);
      expect(getNotificationsSnapshot()[0].message).toBeUndefined();
      expect(logLines().map(line => line.level)).toEqual(['info']);
    });
  });

  it('says a run was queued when a call after its submission fails', async () => {
    const h = host();
    h.submit.mockImplementationOnce(async () => ({ run_id: 'first', status: 'pending' } as RunRecord))
      .mockImplementationOnce(async () => { throw new Error('connection reset'); });

    await run({ batch: 2 }, h);

    expect(getRuns().map(item => item.run_id)).toEqual(['first']);
    expect(toasts()).toEqual([['warning', 'Run queued']]);
    expect(logLines().at(-1)).toMatchObject({ level: 'warn', run_id: 'workflow' });
    expect(store.get(consoleOpenAtom)).toBe(true);
  });

  it('reports a failed request as a failed run and opens the console', async () => {
    const h = host({ submit: vi.fn(async () => { throw new Error('engine offline'); }) });

    await run({}, h);

    expect(toasts()).toEqual([['error', 'Run failed']]);
    expect(logLines().at(-1)).toMatchObject({ level: 'error', message: 'Run failed: engine offline' });
    expect(store.get(consoleOpenAtom)).toBe(true);
    expect(h.cloudRuns.reconcileSubmission).not.toHaveBeenCalled();
  });
});

describe('Run selected', () => {
  it('runs the selected nodes under a name of its own', async () => {
    const h = host();

    await run({ targetNodes: ['qc_00000002'] }, h);

    expect(h.submit.mock.calls[0][1]).toMatchObject({ target_nodes: ['qc_00000002'], name: 'RNA-seq QC (selection)' });
    expect(h.submit.mock.calls[0][1]).not.toHaveProperty('dry_run');
    expect(h.resolve).not.toHaveBeenCalled();
    expect(getRuns()[0]).toMatchObject({ execution_plan: ['qc_00000002'], workflow_name: 'RNA-seq QC (selection)' });
  });

  it('does nothing without a selection', async () => {
    const h = host();
    await run({ targetNodes: [] }, h);
    expect(h.validate).not.toHaveBeenCalled();
  });

  it('has the engine check only what runs: the selection and what it reads from', async () => {
    // The engine answers for the part it was asked about: a node outside it that is not ready says nothing.
    const h = host({
      validate: vi.fn(async (_workflow: Workflow, targetNodes?: readonly string[]) => (targetNodes
        ? { valid: true, errors: [] }
        : { valid: false, errors: ["Node 'tax' (mmseqs2_taxonomy_assignment) missing required input 'input_fasta'"] })),
    });

    await run({ targetNodes: ['qc_00000002'] }, h);

    expect(h.validate).toHaveBeenCalledWith(expect.anything(), ['qc_00000002']);
    expect(toasts()).toEqual([]);
    expect(h.submit).toHaveBeenCalledOnce();
  });

  it('logs a failure and opens the console without a toast', async () => {
    const h = host({ submit: vi.fn(async () => { throw new Error('engine offline'); }) });

    await run({ targetNodes: ['qc_00000002'] }, h);

    expect(toasts()).toEqual([]);
    expect(logLines().at(-1)).toMatchObject({ level: 'error', message: 'Selected run failed: engine offline' });
    expect(store.get(consoleOpenAtom)).toBe(true);
  });
});

describe('a sample sheet', () => {
  const samples = [
    { rowIndex: 0, name: 'Sample A', workflow: { ...workflow, id: 'wf-a' }, parameters: { sample: 'A' } },
    { rowIndex: 1, name: 'Sample B', workflow: { ...workflow, id: 'wf-b' }, parameters: { sample: 'B' } },
  ];

  it('queues one run per row with its own workflow and parameters, without asking', async () => {
    const h = host({ validate: vi.fn(async () => ({ valid: false, errors: ['refreshes the indicator only'] })) });

    await run({ samples }, h);

    expect(mocks.promptDialog).not.toHaveBeenCalled();
    expect(h.submit.mock.calls.map(([wf, options]) => [wf.id, options.name, options.parameters])).toEqual([
      ['wf-a', 'Sample A', { sample: 'A' }], ['wf-b', 'Sample B', { sample: 'B' }],
    ]);
    expect(getRuns().map(item => [item.run_id, item.workflow_id])).toEqual([['run-2', 'wf-b'], ['run-1', 'wf-a']]);
    expect(toasts()).toEqual([['success', '2 runs queued from sample sheet']]);
  });

  it('reports a row that failed as the sheet failing, without opening the console', async () => {
    const h = host();
    h.submit.mockImplementationOnce(async () => ({ run_id: 'first', status: 'pending' } as RunRecord))
      .mockImplementationOnce(async () => { throw new Error('quota'); });

    await run({ samples }, h);

    expect(toasts()).toEqual([['error', 'Sample sheet batch failed']]);
    expect(logLines().at(-1)).toMatchObject({ level: 'error', message: 'Sample sheet batch failed: From row 2 (Sample B) on, no run was started: quota' });
    expect(store.get(consoleOpenAtom)).toBe(false);
  });
});

describe('cloud runs', () => {
  const cloudResult = (runId: string) => ({
    run_id: runId, status: 'submitted', cloud: true, workflow_name: 'RNA-seq QC',
  }) as unknown as RunRecord;

  it('sends Run on Cloud with its uploaded inputs and the compute choice, and follows the run it started', async () => {
    const h = host({ submit: vi.fn(async () => cloudResult('cloud-1')) });
    h.cloudRuns.rememberSource.mockImplementation(() => expect(getRuns()).toEqual([]));

    await run({ mode: 'cloud' }, h);

    expect(mocks.uploadWorkspaceFileToCloud).toHaveBeenCalledExactlyOnceWith('reads.fq', 'reads.fq');
    expect(mocks.confirmDialog).toHaveBeenCalledOnce();
    expect(mocks.confirmDialog.mock.invocationCallOrder[0]).toBeLessThan(mocks.uploadWorkspaceFileToCloud.mock.invocationCallOrder[0]);
    const options = vi.mocked(h.submit).mock.calls[0][1];
    expect(options).toMatchObject({
      forceCloud: true, name: 'RNA-seq QC',
      inputs: { artifacts: { 'reads.fq': { uploadKey: 'uploads/reads.fq', kind: 'file' } } },
    });
    expect(options.compute).toBeDefined();
    expect(options).not.toHaveProperty('no_cache');
    expect(h.cloudRuns.rememberSource).toHaveBeenCalledExactlyOnceWith('cloud-1', workflow);
    expect(getRuns()[0]).toMatchObject({
      run_id: 'cloud-1', workflow_id: 'wf-open', status: 'pending', options: { cloud: true },
    });
    expect(h.cloudRuns.poll).toHaveBeenCalledExactlyOnceWith('cloud-1', expect.objectContaining({
      workflow_id: 'wf-open', execution_plan: ['reads_00000001', 'qc_00000002'],
    }));
    expect(isOwnRunId('cloud-1')).toBe(true);
    expect(logLines()).toEqual([expect.objectContaining({ run_id: 'cloud-1', node_id: 'engine', level: 'info' })]);
  });

  const uploaded: Workflow = { ...workflow, nodes: [{ ...workflow.nodes[0], params: { file: 'uploads/reads.fq' } }, ...workflow.nodes.slice(1)] };

  it('runs the hosted editor\'s Run in the cloud on verified uploads, without the cache switch or a dependency check', async () => {
    const h = host({ editorMode: true, submit: vi.fn(async () => cloudResult('hosted-1')) });
    mocks.verifyCloudUploads.mockResolvedValue(new Set(['uploads/reads.fq']));
    setSetting('bionodulo.cacheEnabled', false);

    await submitWorkflowRun({ workflow: uploaded, mode: 'cloud', dryRun: false, batch: 1 }, h);

    expect(h.resolve).not.toHaveBeenCalled();
    expect(mocks.uploadWorkspaceFileToCloud).not.toHaveBeenCalled();
    expect(mocks.verifyCloudUploads).toHaveBeenCalledExactlyOnceWith(['uploads/reads.fq']);
    const options = vi.mocked(h.submit).mock.calls[0][1];
    expect(options).not.toHaveProperty('no_cache');
    expect(options.inputs).toEqual({ artifacts: { 'uploads/reads.fq': { uploadKey: 'uploads/reads.fq', kind: 'file' } } });
    expect(getRuns()[0]).toMatchObject({ run_id: 'hosted-1', options: { cloud: true } });
  });

  it('refuses a hosted run whose input is not a verified upload', async () => {
    const h = host({ editorMode: true });

    await submitWorkflowRun({ workflow: uploaded, mode: 'cloud' }, h);

    expect(h.submit).not.toHaveBeenCalled();
    expect(toasts()).toEqual([['error', 'Run failed']]);
    expect(logLines().at(-1)?.message).toContain("'uploads/reads.fq' in input_file, field File. Upload the file in Files");
  });

  it('looks for the run of a submission whose answer was lost instead of calling it failed', async () => {
    const lost = new CloudRunSubmissionError('The cloud run submission response timed out after 180 seconds.', true, 'cloud-row');
    const h = host({ submit: vi.fn(async () => { throw lost; }) });

    await run({ mode: 'cloud' }, h);

    // Looked for by the cloud row it submitted, listed under the tab it was started from.
    expect(h.cloudRuns.reconcileSubmission).toHaveBeenCalledExactlyOnceWith(
      'cloud-row', 'wf-open', { sentAt: expect.any(Number), stopped: expect.any(Function) });
    const { stopped } = h.cloudRuns.reconcileSubmission.mock.calls[0][2];
    expect(stopped()).toBe(false);
    // The press is over, and a Stop is still for it; one of another workflow is not.
    expect(haltSubmission('wf-other')).toBeNull();
    expect(stopped()).toBe(false);
    expect(haltSubmission('wf-open')).toBeNull();
    expect(stopped()).toBe(true);
    expect(toasts()).toEqual([['warning', 'Run submission outcome unknown']]);
    expect(logLines().at(-1)).toMatchObject({ level: 'warn', run_id: 'cloud' });
  });

  it('calls a refused cloud submission a failed cloud run', async () => {
    const refused = new CloudRunSubmissionError('Not enough credits', false, 'cloud-row');
    const h = host({ submit: vi.fn(async () => { throw refused; }) });

    await run({ mode: 'cloud' }, h);

    expect(h.cloudRuns.reconcileSubmission).toHaveBeenCalledExactlyOnceWith(undefined, undefined);
    expect(toasts()).toEqual([['error', 'Cloud run failed']]);
    expect(logLines().at(-1)).toMatchObject({ level: 'error', message: 'Not enough credits' });
  });
});

describe('a run in a tab from before an update, whose code is no longer there', () => {
  const LOAD_FAILED = 'This part of the editor could not be loaded';
  const gone = () => new TypeError('Failed to fetch dynamically imported module: https://x/assets/cloudFileList-1.js');
  const uploads: Workflow = { ...workflow, nodes: [{ ...workflow.nodes[0], params: { file: 'uploads/reads.fq' } }] };

  function expectOnlyReload() {
    expect(getNotificationsSnapshot()).toEqual([expect.objectContaining({
      tone: 'error', title: LOAD_FAILED, duration: 0, actions: [expect.objectContaining({ label: 'Reload' })],
    })]);
    expect(logLines()).toEqual([]);
    expect(store.get(consoleOpenAtom)).toBe(false);
    expect(store.get(runSubmittingAtom)).toBe(false);
  }

  it('offers Reload instead of the browser\'s words, submits nothing, and lets the next press work', async () => {
    const h = host({ editorMode: true });
    mocks.verifyCloudUploads.mockRejectedValueOnce(gone());
    await submitWorkflowRun({ workflow: uploads, mode: 'cloud' }, h);
    expect(h.submit).not.toHaveBeenCalled();
    expectOnlyReload();

    mocks.verifyCloudUploads.mockResolvedValue(new Set(['uploads/reads.fq']));
    await submitWorkflowRun({ workflow: uploads, mode: 'cloud' }, h);
    expect(h.submit).toHaveBeenCalledOnce();
  });

  it('keeps the runs of a batch that were sent before', async () => {
    const h = host();
    h.submit.mockImplementationOnce(async () => ({ run_id: 'first', status: 'pending' } as RunRecord))
      .mockImplementationOnce(async () => { throw gone(); });
    expect(await run({ batch: 3 }, h)).toEqual(['first']);
    expect(getRuns().map(item => item.run_id)).toEqual(['first']);
    expectOnlyReload();
  });

  describe('and the engine refused the run', () => {
    afterEach(() => { vi.doUnmock('../features/runs/runRefusal'); });
    // The import itself cannot be made to fail with the browser's error: vitest puts one of its own around it.
    const refusalsFailWith = (error: Error) => vi.doMock('../features/runs/runRefusal', () => ({
      get readRefusal() { throw error; }, get refusalText() { throw error; }, get refuseWithErrors() { throw error; },
    }));

    it('offers Reload when the code that reads refusals is gone', async () => {
      refusalsFailWith(gone());
      await run({}, host({ submit: vi.fn(async () => { throw new ApiError('refused', 422, 'Unprocessable Entity', {}); }) }));
      expectOnlyReload();
    });

    it('does not hide another failure of that code', async () => {
      refusalsFailWith(new Error('broken module'));
      await expect(run({}, host({ submit: vi.fn(async () => { throw new ApiError('refused', 422, 'Unprocessable Entity', {}); }) })))
        .rejects.toThrow('broken module');
      expect(store.get(runSubmittingAtom)).toBe(false);
    });
  });

  it('tells the website\'s refusal for missing files in its own words, with Reload', async () => {
    vi.doMock('../features/runs/cloudFileRefusal', () => ({ get describeMissingFiles() { throw gone(); } }));
    try {
      const missing = [{ path: 'reads.fq' }] as never;
      const h = host({ submit: vi.fn(async () => { throw new CloudRunSubmissionError('reads.fq is missing', false, 'row', 422, missing); }) });
      await run({ mode: 'cloud' }, h);
      expect(getNotificationsSnapshot().map(item => [item.title, item.message])).toEqual([
        ['Cloud run failed', 'reads.fq is missing'], [LOAD_FAILED, expect.any(String)],
      ]);
    } finally {
      vi.doUnmock('../features/runs/cloudFileRefusal');
    }
  });
});

describe('one submission at a time', () => {
  it('ignores a second press while the first is out, whichever control it came from', async () => {
    let answer!: (record: RunRecord) => void;
    const h = host();
    h.submit.mockImplementationOnce(() => new Promise<RunRecord>(resolve => { answer = resolve; }));

    const first = run({}, h);
    await vi.waitFor(() => expect(h.submit).toHaveBeenCalledOnce());
    await run({ mode: 'cloud' }, h);
    await run({ targetNodes: ['qc_00000002'] }, h);
    expect(store.get(runSubmittingAtom)).toBe(true);
    answer({ run_id: 'only', status: 'pending' } as RunRecord);
    await first;

    expect(h.submit).toHaveBeenCalledOnce();
    expect(store.get(runSubmittingAtom)).toBe(false);
    await run({}, h);
    expect(h.submit).toHaveBeenCalledTimes(2);
  });
});

describe('a run started on this person\'s behalf elsewhere', () => {
  it('becomes theirs, with its messages armed', () => {
    claimRun('assistant-run', 'RNA-seq QC');
    expect(isOwnRunId('assistant-run')).toBe(true);
    expect(runFeedback.phaseOf('assistant-run')).toBe('queued');
  });
});

describe('workflowExecutionPlan', () => {
  it('leaves out notes and reroutes, and keeps only the targets when there are any', () => {
    expect(workflowExecutionPlan(workflow)).toEqual(['reads_00000001', 'qc_00000002']);
    expect(workflowExecutionPlan(workflow, ['qc_00000002', 'note_00000003'])).toEqual(['qc_00000002']);
  });
});
