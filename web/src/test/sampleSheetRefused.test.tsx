// A sample sheet whose row leaves a required input empty: the refusal names
// the row and the column, Issues is not opened onto an empty list, and the
// dialog keeps the sheet when nothing was started.
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { SampleSheetRun } from '../components/modals/BatchSampleSheetModal';
import { issuesAtom, issueSourcesAtom } from '../features/issues/issuesStore';
import { submitWorkflowRun, type RunSubmissionHost } from '../features/runs/runSubmission';
import { setLanguage } from '../i18n';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
import { openPanelsAtom } from '../state/layoutAtoms';
import type { ObjectInfo, RunRecord, Workflow } from '../types';

const store = getDefaultStore();
const objectInfo: ObjectInfo = {
  aligner: {
    id: 'aligner', display_name: 'Aligner', category: 'Align',
    input_types: { required: { reads: { type: 'FILE' } } }, return_types: ['BAM'], return_names: ['bam'],
  },
};
const base: Workflow = {
  id: 'wf-sheet', version: '2.0', app: 'bionodulo', name: 'Sheet', description: '', outputs: {},
  nodes: [{ id: 'align', type: 'aligner', position: [0, 0], params: { reads: '/data/a.fq' } }], edges: [],
};
const sample = (rowIndex: number, name: string, reads: string): SampleSheetRun => ({
  rowIndex, name, workflow: { ...base, name, nodes: [{ ...base.nodes[0], params: { reads } }] }, columns: { 'align::reads': 'reads' },
});

function host() {
  return {
    editorMode: false, objectInfo,
    validate: vi.fn(async () => ({ valid: true, errors: [] })),
    resolve: vi.fn(async () => null),
    submit: vi.fn(async () => ({ run_id: 'r', status: 'pending' }) as RunRecord),
    cloudRuns: { poll: vi.fn(), rememberSource: vi.fn(), reconcileSubmission: vi.fn() },
  } as unknown as RunSubmissionHost & { submit: ReturnType<typeof vi.fn> };
}

beforeEach(async () => {
  await setLanguage('en');
  dismissAllNotifications();
  store.set(openPanelsAtom, []);
  store.set(issueSourcesAtom, { workflow: base, objectInfo, resolveReport: null, localHost: false, hostChecks: false });
});

describe('the run gate and a sample sheet', () => {
  it('names the row and the column a sheet left empty, and opens no empty Issues', async () => {
    const h = host();
    const started = await submitWorkflowRun({
      mode: 'local', workflow: base, samples: [sample(0, 's1', '/data/1.fq'), sample(1, 's2', '')],
    }, h);
    expect(started).toEqual([]);
    expect(h.submit).not.toHaveBeenCalled();
    const gate = getNotificationsSnapshot().find(note => note.id === 'run-gate');
    expect(gate?.title).toBe('Fix 1 row of the sheet before running');
    expect(gate?.message).toBe('Row 2 (s2): column "reads" is empty, and Aligner needs it');
    expect(store.get(issuesAtom)).toEqual([]);
    expect(store.get(openPanelsAtom)).not.toContain('issues');
  });

  it.each(['local', 'cloud'] as const)('sends nothing while a cell is no value of its input, and quotes no more than its start: %s', async mode => {
    const h = host();
    const text = 'x'.repeat(60);
    const wrong = { ...sample(1, 's2', '/data/2.fq'), refused: [{ column: 'threads', text, reason: 'Aligner: Enter a whole number' }] };
    const started = await submitWorkflowRun({ mode, workflow: base, samples: [sample(0, 's1', '/data/1.fq'), wrong] }, h);
    expect(started).toEqual([]);
    expect(h.submit).not.toHaveBeenCalled();
    const gate = getNotificationsSnapshot().find(note => note.id === 'run-gate');
    expect(gate?.title).toBe('Fix 1 row of the sheet before running');
    expect(gate?.message).toBe(`Row 2 (s2): column "threads" holds "${'x'.repeat(40)}...". Aligner: Enter a whole number`);
  });

  it('counts rows, and lists a problem of the workflow itself in Issues as before', async () => {
    const emptyBase: Workflow = { ...base, nodes: [{ ...base.nodes[0], params: { reads: '' } }] };
    store.set(issueSourcesAtom, { workflow: emptyBase, objectInfo, resolveReport: null, localHost: false, hostChecks: false });
    // The sheet fills Reads only for its first row; the other rows leave it as the workflow has it.
    const rows = [sample(0, 's1', '/data/1.fq'), { ...sample(1, 's2', ''), columns: {} }];
    const started = await submitWorkflowRun({ mode: 'local', workflow: emptyBase, samples: rows }, host());
    expect(started).toEqual([]);
    expect(getNotificationsSnapshot().find(note => note.id === 'run-gate')?.title).toBe('Fix 1 issue before running');
    expect(store.get(openPanelsAtom)).toContain('issues');

    dismissAllNotifications();
    await submitWorkflowRun({
      mode: 'local', workflow: base, samples: [sample(0, 's1', ''), sample(1, 's2', '/data/2.fq'), sample(2, 's3', '')],
    }, host());
    const gate = getNotificationsSnapshot().find(note => note.id === 'run-gate');
    expect(gate?.title).toBe('Fix 2 rows of the sheet before running');
    expect(gate?.message).toBe('Row 1 (s1): column "reads" is empty, and Aligner needs it\nRow 3 (s3): column "reads" is empty, and Aligner needs it');
  });
});

describe('the sample sheet dialog', () => {
  async function fillSheet(onSubmit: (runs: SampleSheetRun[]) => Promise<readonly string[]>, onClose = vi.fn()) {
    const { default: BatchSampleSheetModal } = await import('../components/modals/BatchSampleSheetModal');
    render(<BatchSampleSheetModal workflow={base} objectInfo={objectInfo} onClose={onClose} onSubmit={onSubmit} />);
    const sheet = 'sample,reads\ns1,/data/1.fq\ns2,';
    fireEvent.change(screen.getByPlaceholderText(/sample,fastq_in/), { target: { value: sheet } });
    return { onClose, sheet };
  }

  it('names the empty cell itself and keeps the sheet, without sending anything', async () => {
    const onSubmit = vi.fn(async () => [] as string[]);
    const { onClose, sheet } = await fillSheet(onSubmit);
    fireEvent.click(screen.getByRole('button', { name: /Queue 2 runs/ }));
    expect(await screen.findByText('Row 2 (s2): column "reads" is empty, and Aligner needs it')).toBeInTheDocument();
    expect(onSubmit).not.toHaveBeenCalled();
    expect(onClose).not.toHaveBeenCalled();
    expect(screen.getByPlaceholderText(/sample,fastq_in/)).toHaveValue(sheet);
  });

  it('stays open with the sheet when the press started nothing for another reason', async () => {
    const onSubmit = vi.fn(async () => [] as string[]);
    const { onClose, sheet } = await fillSheet(onSubmit);
    fireEvent.change(screen.getByPlaceholderText(/sample,fastq_in/), { target: { value: `${sheet}/data/2.fq` } });
    fireEvent.click(screen.getByRole('button', { name: /Queue 2 runs/ }));
    await waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1));
    expect(await screen.findByText('No run was started. The sheet is kept: fix what the message says and queue the runs again.')).toBeInTheDocument();
    expect(onClose).not.toHaveBeenCalled();
    expect(screen.getByPlaceholderText(/sample,fastq_in/)).toHaveValue(`${sheet}/data/2.fq`);
  });

  it('closes once runs were started', async () => {
    const onSubmit = vi.fn(async () => ['r1', 'r2']);
    const { onClose, sheet } = await fillSheet(onSubmit);
    fireEvent.change(screen.getByPlaceholderText(/sample,fastq_in/), { target: { value: `${sheet}/data/2.fq` } });
    fireEvent.click(screen.getByRole('button', { name: /Queue 2 runs/ }));
    await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1));
    expect(onSubmit.mock.calls[0][0][1].columns).toEqual({ 'align::reads': 'reads' });
  });
});
