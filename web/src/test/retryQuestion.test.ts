// Retry repeats a run as it was. Somebody who corrected the workflow since is
// asked first, with what differs by name and never by value.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { askBeforeRetry } from '../features/runs/retryQuestion';
import { createRetryRunHandler } from '../features/runs/runActions';
import { setLanguage } from '../i18n';
import { getDialogSnapshot, resolveDialog } from '../state/dialogs';
import { setRuns } from '../state/runs';
import type { ObjectInfo, RunRecord, Workflow } from '../types';

const mocks = vi.hoisted(() => ({ apiGet: vi.fn(), apiPost: vi.fn() }));
vi.mock('../api/client', async importOriginal => ({ ...await importOriginal<typeof import('../api/client')>(), ...mocks }));
vi.mock('../state/logging', () => ({ logError: vi.fn() }));

const objectInfo = { filter_rows: {
  id: 'filter_rows', display_name: 'Filter Rows', category: 'data',
  input_types: { required: { table: { type: 'FILE' }, column: { type: 'STRING' } }, optional: { api_key: { type: 'STRING' } } },
} } as unknown as ObjectInfo;

const flow = (params: Record<string, unknown>, more: Partial<Workflow> = {}): Workflow => ({
  id: 'wf', version: '2.0', app: 'bionodulo', name: 'Genes', description: '', edges: [], outputs: {},
  nodes: [{ id: 'filter', type: 'filter_rows', position: [0, 0], params }],
  ...more,
} as unknown as Workflow);
const run = { run_id: 'r1', workflow_id: 'wf', workflow_name: 'Genes', status: 'error', start_time: '2026-12-01T10:00:00Z' } as RunRecord;
/** The engine's record of the run: `targets` are the steps of a selection, none for a run of the whole workflow. */
const stored = (workflow = flow({ column: 'nosuch' }), targets: string[] = []) => (
  { workflow, result: { metadata: { target_nodes: targets } } });
const choicesOf = (dialog: Awaited<ReturnType<typeof question>>) => (
  dialog.choices?.map(({ label, primary }) => [label, Boolean(primary)]));
const question = () => vi.waitFor(() => {
  const [dialog] = getDialogSnapshot();
  expect(dialog).toBeDefined();
  return dialog;
});
const answer = async (value: string | null) => {
  const dialog = await question();
  resolveDialog(dialog.id, value);
  return dialog;
};

beforeEach(async () => {
  await setLanguage('en');
  mocks.apiGet.mockReset().mockResolvedValue(stored());
  mocks.apiPost.mockReset().mockResolvedValue({ run_id: 'again' });
});
afterEach(() => {
  for (const { id } of getDialogSnapshot()) resolveDialog(id, null);
  setRuns([]);
});

describe('the question before Retry', () => {
  it('names what has changed and offers the workflow as it is now', async () => {
    const asked = askBeforeRetry(run, flow({ column: 'sample', api_key: 'made-up-value' }), objectInfo);
    const dialog = await answer('now');
    expect(dialog.title).toBe('The open workflow is not what this run ran');
    expect(dialog.message).toMatch(/^Retry repeats "Genes · .*\d.*" with the settings it had\. Different in the open workflow: Filter Rows: Column, API key\.$/i);
    expect(dialog.message).not.toContain('made-up-value');
    expect(choicesOf(dialog)).toEqual([['Repeat the old run', false], ['Run it as it is now', true]]);
    await expect(asked).resolves.toEqual({ now: true });
  });

  it('highlights repeating the run of a sample sheet\'s row, whose values the open workflow never had', async () => {
    const open = flow({ column: 'sample' });
    // As BatchSampleSheetModal makes a row: the same id, the values in the steps and the sample's name.
    const row: Workflow = { ...open, nodes: open.nodes.map(node => ({ ...node, params: { ...node.params, table: 's1.tsv' } })), name: 'Sample 1' };
    mocks.apiGet.mockResolvedValue(stored(row));
    const asked = askBeforeRetry({ ...run, workflow_name: 'Sample 1' }, open, objectInfo);
    const dialog = await answer('repeat');
    expect(dialog.message).toMatch(/^Retry repeats "Sample 1 · .*" with the settings it had\. Different in the open workflow: Filter Rows: Table\.$/i);
    expect(`${dialog.title} ${dialog.message}`).not.toMatch(/chang/i);
    expect(choicesOf(dialog)).toEqual([['Repeat the old run', true], ['Run it as it is now', false]]);
    await expect(asked).resolves.toBe('repeat');
  });

  describe('for a run of selected steps', () => {
    const step = (id: string) => ({ ...flow({ column: 'x' }).nodes[0], id });

    it('hands back those that are still in the open workflow, and says that only they run', async () => {
      mocks.apiGet.mockResolvedValue(stored(undefined, ['filter', 'removed']));
      const asked = askBeforeRetry(run, flow({}, { nodes: [step('filter'), step('long')] }), objectInfo);
      expect((await answer('now')).message).toMatch(/Either way only those steps run again/);
      await expect(asked).resolves.toEqual({ now: true, targetNodes: ['filter'] });
    });

    it('offers only the old run when none of them is there any more', async () => {
      mocks.apiGet.mockResolvedValue(stored(undefined, ['filter']));
      const asked = askBeforeRetry(run, flow({}, { nodes: [step('long')] }), objectInfo);
      const dialog = await answer('repeat');
      expect(dialog.message).toMatch(/none of them is in the open workflow\.$/);
      expect(choicesOf(dialog)).toEqual([['Repeat the old run', true]]);
      await expect(asked).resolves.toBe('repeat');
    });

    it('says that the whole workflow would run when the run left no record of what it was for', async () => {
      mocks.apiGet.mockResolvedValue({ workflow: flow({ column: 'nosuch' }), result: null });
      const asked = askBeforeRetry(run, flow({ column: 'sample' }), objectInfo);
      expect((await answer('now')).message).toMatch(/Running it as it is now runs the whole workflow\.$/);
      await expect(asked).resolves.toEqual({ now: true });
    });
  });

  it('asks nothing when a run of the open workflow would do the same', async () => {
    const moved = flow({ column: 'nosuch' });
    moved.name = 'Another name';
    moved.nodes = [{ ...moved.nodes[0], position: [300, 40], ui: { title: 'My filter' } }];
    await expect(askBeforeRetry(run, moved, objectInfo)).resolves.toBe('repeat');
    // The same workflow, opened again from a file: it has another id.
    await expect(askBeforeRetry(run, flow({ column: 'nosuch' }, { id: 'copy' }), objectInfo)).resolves.toBe('repeat');
    expect(getDialogSnapshot()).toEqual([]);
  });

  it('says so when another workflow is open, and does not offer to run that one', async () => {
    const asked = askBeforeRetry(run, flow({ column: 'x' }, { id: 'other', name: 'Reads' }), objectInfo);
    const dialog = await answer('repeat');
    expect(dialog.message).toMatch(/This run is of "Genes".*"Reads", is another one and does not run/);
    expect(dialog.choices?.map(choice => choice.value)).toEqual(['repeat']);
    await expect(asked).resolves.toBe('repeat');
  });

  it('asks nothing in an empty tab, or when the run cannot be read', async () => {
    await expect(askBeforeRetry(run, flow({}, { id: 'blank', nodes: [] }), objectInfo)).resolves.toBe('repeat');
    mocks.apiGet.mockRejectedValue(new Error('gone'));
    await expect(askBeforeRetry(run, flow({ column: 'sample' }), objectInfo)).resolves.toBe('repeat');
    expect(getDialogSnapshot()).toEqual([]);
  });
});

describe('Retry', () => {
  const retry = (beforeRepeat: () => Promise<{ repeat: boolean; startedInstead?: string }>) => (
    createRetryRunHandler({ openCloudWorkflow: vi.fn(), pollCloudRun: vi.fn(), beforeRepeat })(run));

  it('repeats the run, starts another in its place, or does nothing, as the person answered', async () => {
    await expect(retry(async () => ({ repeat: true }))).resolves.toBe('again');
    expect(mocks.apiPost).toHaveBeenCalledExactlyOnceWith('/api/runs/r1/retry');
    mocks.apiPost.mockClear();
    await expect(retry(async () => ({ repeat: false, startedInstead: 'new' }))).resolves.toBe('new');
    await expect(retry(async () => ({ repeat: false }))).resolves.toBeUndefined();
    expect(mocks.apiPost).not.toHaveBeenCalled();
  });
});
