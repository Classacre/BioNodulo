// A sample sheet of the hosted editor, from the press to the requests the
// website gets: which uploads each row lists, on which machine it runs, what
// is said when a row cannot be started, and what becomes of the tab's own
// cloud workflow, into which every row is saved.
import { act, renderHook } from '@testing-library/react';
import { createStore, getDefaultStore, Provider } from 'jotai';
import { createElement, type ReactNode } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { CloudMissingFile, RunInputs, WorkflowRow } from '@bionodulo/contract';
import type { Workflow } from '../types';

const website = vi.hoisted(() => ({
  createCloudWorkflow: vi.fn(), getCloudWorkflow: vi.fn(), listCloudWorkflows: vi.fn(), saveCloudWorkflow: vi.fn(),
  submitCloudRun: vi.fn(),
}));
const listing = vi.hoisted(() => ({ verifyCloudUploads: vi.fn() }));
vi.mock('../api/website', async original => ({ ...await original<typeof import('../api/website')>(), ...website }));
vi.mock('../api/cloudFileList', async original => ({ ...await original<typeof import('../api/cloudFileList')>(), ...listing }));
vi.mock('../state/logging', () => ({ logError: vi.fn() }));

import { submitCloudRun, type RunOptions } from '../api/runs';
import { CloudRunSubmissionError, rowToWorkflow, WebsiteApiError, workflowDefinition } from '../api/website';
import type { SampleSheetRun } from '../components/modals/BatchSampleSheetModal';
import { saveMarks } from '../features/auditLog/saveMarks';
import { workflowChanges, type WorkflowChanges } from '../features/auditLog/workflowChanges';
import { haltSubmission, submitWorkflowRun, type RunSubmissionHost } from '../features/runs/runSubmission';
import { workflowDocuments } from '../features/workflow/documents';
import { useWorkflow } from '../hooks/workflow/useWorkflow';
import { setLanguage } from '../i18n';
import { cloudConfigAtom, computeSpecAtom } from '../state/appAtoms';
import { flushLogs, logsAtom, setLogs } from '../state/logs';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
import { writeOpenWorkflows } from '../state/openWorkflows';
import { getRuns, setRuns } from '../state/runs';
import type { ObjectInfo } from '../types';

const store = getDefaultStore();
const catalogue = {
  input_file: { id: 'input_file', display_name: 'Input File', category: 'Input', input_types: { required: { file: { type: 'FILE' } } } },
  bowtie2: { id: 'bowtie2', display_name: 'Bowtie 2', category: 'Align', input_types: { required: { ref_file: { type: 'FASTA|INDEX_DIR' } } } },
  text: { id: 'text', display_name: 'Text', category: 'Util', input_types: { required: { value: { type: 'STRING' } } } },
} as unknown as ObjectInfo;

const GENOME = 'uploads/t/ref__genome.fa';
const reads = (row: number) => `uploads/t/${row}__reads.fq`;
const step = (id: string, type: string, params: Record<string, unknown>) => ({ id, type, position: [0, 0] as [number, number], params });
const sheetOf = (name: string, nodes: Workflow['nodes'], rest: Partial<Workflow> = {}): Workflow => (
  { id: 'wf', version: '2.0', app: 'bionodulo', name, description: '', edges: [], outputs: {}, ...rest, nodes }
);
/** A row whose reads are its own and whose genome every row uses. */
const row = (index: number, nodes = [step('reads', 'input_file', { file: reads(index) }), step('genome', 'input_file', { file: GENOME })]): SampleSheetRun => (
  { rowIndex: index, name: `S${index}`, workflow: sheetOf(`S${index}`, nodes), parameters: {} }
);
const rows = (count: number) => Array.from({ length: count }, (_, index) => row(index));
const artifact = (key: string, kind = 'file') => ({ [key]: { uploadKey: key, kind } });

/** Throws once the account the press was made in is not the open one any more. */
let ensureOwner = () => {};

/** The hosted editor with the real submission behind it; only saving and the website are stand-ins. */
function hosted(patch: Partial<RunSubmissionHost> = {}) {
  const persist = vi.fn(async (_wf: Workflow) => ({ id: 'row', revision: 'r1' }));
  const reconcileSubmission = vi.fn();
  const host = {
    editorMode: true, objectInfo: catalogue, validate: vi.fn(), resolve: vi.fn(),
    cloudRuns: { poll: vi.fn(), rememberSource: vi.fn(), reconcileSubmission },
    submit: vi.fn((wf: Workflow, options: RunOptions) => submitCloudRun(wf, options, { ensureOwner, persist })),
    ...patch,
  } as unknown as RunSubmissionHost;
  const press = (samples: SampleSheetRun[], mode: 'cloud' | 'local' = 'cloud') => (
    submitWorkflowRun({ workflow: samples[0].workflow, mode, samples }, host)
  );
  return { host, persist, reconcileSubmission, press };
}

const requests = () => website.submitCloudRun.mock.calls.map(([, compute, inputs]) => ({ compute, inputs: inputs as RunInputs | undefined }));
const message = () => getNotificationsSnapshot().at(-1)?.message;
const lastLine = () => { flushLogs(); return store.get(logsAtom).at(-1)?.message; };

beforeEach(async () => {
  await setLanguage('en');
  vi.resetAllMocks();
  ensureOwner = () => {};
  listing.verifyCloudUploads.mockImplementation(async (keys: string[]) => new Set(keys));
  website.submitCloudRun.mockImplementation(async () => ({ runId: `run-${website.submitCloudRun.mock.calls.length}` }));
});
afterEach(() => {
  dismissAllNotifications();
  setRuns([]);
  setLogs([]);
});

describe('the uploads of a sheet', () => {
  it('lists for every row the uploads of its own workflow, and asks once about all of them', async () => {
    const { press } = hosted();

    await expect(press(rows(2))).resolves.toEqual(['run-1', 'run-2']);

    expect(requests().map(({ inputs }) => inputs)).toEqual([
      { artifacts: { ...artifact(reads(0)), ...artifact(GENOME) } },
      { artifacts: { ...artifact(reads(1)), ...artifact(GENOME) } },
    ]);
    expect(listing.verifyCloudUploads).toHaveBeenCalledExactlyOnceWith([reads(0), GENOME, reads(1)]);
  });

  it('makes one check, 200 saves and 200 submissions of 200 rows', async () => {
    const { press, persist } = hosted();

    await expect(press(rows(200))).resolves.toHaveLength(200);

    expect(listing.verifyCloudUploads).toHaveBeenCalledOnce();
    expect(listing.verifyCloudUploads.mock.calls[0][0]).toHaveLength(201);
    expect(persist).toHaveBeenCalledTimes(200);
    expect(website.submitCloudRun).toHaveBeenCalledTimes(200);
  });

  it('starts nothing when one row lacks a file, and names the row, the sample, the file, the step and the field', async () => {
    listing.verifyCloudUploads.mockImplementation(async (keys: string[]) => new Set(keys.filter(key => key !== reads(1))));
    const { press, persist } = hosted();

    await expect(press(rows(3))).resolves.toEqual([]);

    expect(persist).not.toHaveBeenCalled();
    expect(website.submitCloudRun).not.toHaveBeenCalled();
    expect(message()).toMatch(/^Nothing was started or charged\. Row 2 \(S1\): 'reads\.fq' in Input File, field File\. Upload the file in Files/);
    dismissAllNotifications();
    await setLanguage('es');
    await press(rows(3));
    expect(message()).toMatch(/^No se ha iniciado ni cobrado nada\. Fila 2 \(S1\): 'reads\.fq' en Input File, campo File\. Sube el archivo/);
  });

  it('counts a file every row lacks once per row, and names three of them', async () => {
    listing.verifyCloudUploads.mockImplementation(async (keys: string[]) => new Set(keys.filter(key => key !== GENOME)));
    const { press } = hosted();

    await press(rows(5));

    expect(message()).toContain("Row 1 (S0): 'genome.fa' in Input File, field File; Row 2 (S1): 'genome.fa' in Input File, field File; Row 3 (S2): 'genome.fa' in Input File, field File; +2 more. Upload");
  });

  it('counts a file a workflow parameter of the row brings', async () => {
    const byName = (index: number, value: string): SampleSheetRun => ({
      ...row(index), parameters: { sample: value },
      workflow: sheetOf(`S${index}`, [step('reads', 'input_file', { file: '{{sample}}' })], { parameters: [{ name: 'sample', type: 'FASTQ' }] }),
    });
    const { press } = hosted();

    await press([byName(0, reads(0)), byName(1, reads(1))]);

    expect(requests().map(({ inputs }) => inputs)).toEqual([{ artifacts: artifact(reads(0)) }, { artifacts: artifact(reads(1)) }]);
  });

  it('lists an upload inside a subgraph, and leaves one there that is not verified to the website', async () => {
    const gone = 'uploads/t/ffff__gone.fq';
    listing.verifyCloudUploads.mockImplementation(async (keys: string[]) => new Set(keys.filter(key => key !== gone)));
    const nested = [step('sub', 'subgraph', { workflow: { edges: [], nodes: [
      step('a', 'input_file', { file: reads(0) }), step('b', 'input_file', { file: gone }),
    ] } })];
    const { press } = hosted();

    await expect(press([row(0, nested)])).resolves.toHaveLength(1);

    expect(requests()[0].inputs).toEqual({ artifacts: artifact(reads(0)) });
  });

  it('sends one file in a field that takes a file or a folder as a file, and a .tar there as a folder', async () => {
    const index = 'uploads/t/2__index.TAR';
    const { press } = hosted();

    await press([row(0, [step('map', 'bowtie2', { ref_file: GENOME })]), row(1, [step('map', 'bowtie2', { ref_file: index })])]);

    expect(requests().map(({ inputs }) => inputs)).toEqual([{ artifacts: artifact(GENOME) }, { artifacts: artifact(index, 'directory') }]);
  });

  it('saves each row for the cloud with the values of its cells, and without a parameter an empty cell unset', async () => {
    const { press, persist } = hosted();

    await press([8, undefined].map((count, index) => row(index, [step('words', 'text', { value: 'x', count })])));

    const saved = persist.mock.calls.map(([wf]) => JSON.parse(JSON.stringify(wf.nodes[0].params)) as unknown);
    expect(saved).toEqual([{ value: 'x', count: 8 }, { value: 'x' }]);
    expect(website.submitCloudRun).toHaveBeenCalledTimes(2);
  });

  it('asks nothing for a sheet whose workflow names no file', async () => {
    const { press } = hosted();

    await expect(press([row(0, [step('a', 'text', { value: 'x' })])])).resolves.toHaveLength(1);

    expect(listing.verifyCloudUploads).not.toHaveBeenCalled();
    expect(requests()[0].inputs).toBeUndefined();
  });

  it('sends nothing when Stop is pressed while the check is out', async () => {
    let answer = (_keys: Set<string>) => {};
    listing.verifyCloudUploads.mockImplementation(() => new Promise(resolve => { answer = resolve; }));
    const { press, persist } = hosted();

    const pressed = press(rows(2));
    await vi.waitFor(() => expect(listing.verifyCloudUploads).toHaveBeenCalled());
    const stopped = haltSubmission('wf');
    answer(new Set([reads(0), reads(1), GENOME]));

    await expect(pressed).resolves.toEqual([]);
    await stopped;
    expect(persist).not.toHaveBeenCalled();
    expect(getNotificationsSnapshot()).toEqual([]);
  });

  it('passes a sheet on the desktop on as before, without uploads and without a machine', async () => {
    const submit = vi.fn(async (_wf: Workflow, _options: RunOptions) => ({ run_id: `local-${submit.mock.calls.length}`, status: 'pending' }));
    const { press } = hosted({ editorMode: false, submit: submit as unknown as RunSubmissionHost['submit'] });

    await press(rows(2), 'local');

    expect(listing.verifyCloudUploads).not.toHaveBeenCalled();
    expect(submit.mock.calls.map(([, options]) => options)).toEqual([
      { name: 'S0', parameters: {}, no_cache: false, sheetRow: true }, { name: 'S1', parameters: {}, no_cache: false, sheetRow: true },
    ]);
  });
});

describe('the machine of a sheet', () => {
  it('is the one the person chose, for every row', async () => {
    const before = store.get(computeSpecAtom);
    store.set(computeSpecAtom, { kind: 'custom', vcpu: 8, ramGb: 64 });
    try {
      await hosted().press(rows(3));
    } finally {
      store.set(computeSpecAtom, before);
    }

    expect(requests().map(({ compute }) => compute)).toEqual(Array(3).fill({ compute: { vcpu: 8, ramGb: 64 } }));
  });
});

describe('a sheet that stops part-way', () => {
  /** The website starts the rows before this one and answers it with an error. */
  const refuseRow = (number: number, error: Error) => {
    website.submitCloudRun.mockImplementation(async () => {
      if (website.submitCloudRun.mock.calls.length === number) throw error;
      return { runId: `run-${website.submitCloudRun.mock.calls.length}` };
    });
  };
  const missing = (node: string): CloudMissingFile => (
    { node, titles: ['Input File'], input: 'file', path: 'data/own.fq', kind: 'file', whole_value: true }
  );

  it.each([
    [1, 'From row 1 (S0) on, no run was started: Concurrent job limit reached (2)'],
    [3, 'From row 3 (S2) on, no run was started: Concurrent job limit reached (2)'],
    [5, 'From row 5 (S4) on, no run was started: Concurrent job limit reached (2)'],
  ])('names row %i, and keeps the runs before it', async (number, text) => {
    refuseRow(number, new CloudRunSubmissionError('Concurrent job limit reached (2)', false, 'row', 429));

    const started = await hosted().press(rows(5));

    expect(started).toHaveLength(number - 1);
    expect(getRuns().map(run => run.run_id).reverse()).toEqual(started);
    expect(website.submitCloudRun).toHaveBeenCalledTimes(number);
    expect(message()).toBe(text);
    expect(lastLine()).toBe(`Sample sheet batch failed: ${text}`);
  });

  it('says it in Spanish', async () => {
    await setLanguage('es');
    refuseRow(2, new CloudRunSubmissionError('Not enough credits', false, 'row', 402));

    await hosted().press(rows(3));

    expect(message()).toBe('Desde la fila 2 (S1) no se ha iniciado ninguna ejecución: Not enough credits');
  });

  it('names the files of that row\'s own workflow, and does not say that nothing was started', async () => {
    refuseRow(3, new CloudRunSubmissionError('Not started: ...', false, 'row', 422, [missing('own')]));
    const samples = rows(5);
    // The step has its title only in the workflow of row 3.
    samples[2] = row(2, [{ ...step('own', 'input_file', { file: reads(2) }), ui: { title: 'Reads of S2' } }]);

    await expect(hosted().press(samples)).resolves.toHaveLength(2);

    expect(message()).toMatch(/^From row 3 \(S2\) on, no run was started: 'data\/own\.fq' in Reads of S2, field File\. Upload/);
    expect(lastLine()).toMatch(/^From row 3 \(S2\) on, no run was started: The cloud does not have these files\. 'data\/own\.fq' in Reads of S2/);
    expect(`${message()}${lastLine()}`).not.toContain('Nothing was started');
  });

  it('says that nothing was charged when it is the first row that lacks a file', async () => {
    refuseRow(1, new CloudRunSubmissionError('Not started: ...', false, 'row', 422, [missing('reads')]));

    await expect(hosted().press(rows(2))).resolves.toEqual([]);

    expect(message()).toMatch(/^From row 1 \(S0\) on, no run was started: Nothing was started or charged\. 'data\/own\.fq' in Input File/);
  });

  it('says that a row the website accepted just before the account changed runs there, and lists it nowhere', async () => {
    let changed = false;
    ensureOwner = () => { if (changed) throw new Error('The account or team changed.'); };
    website.submitCloudRun.mockImplementation(async () => {
      changed = website.submitCloudRun.mock.calls.length === 2;
      return { runId: `run-${website.submitCloudRun.mock.calls.length}` };
    });

    await expect(hosted().press(rows(3))).resolves.toEqual(['run-1']);

    expect(website.submitCloudRun).toHaveBeenCalledTimes(2);
    expect(getRuns().map(run => run.run_id)).toEqual(['run-1']);
    expect(message()).toBe("The rows up to row 2 (S1) run there and use that account's credits. No run was started after it. Sign in to that account again to follow or stop them.");
    expect(lastLine()).toContain('The run was started in the account used before.');
    expect(`${message()}${lastLine()}`).not.toMatch(/failed|no run was started:/i);
  });

  it('does not say of a row whose answer was lost that it was not started', async () => {
    refuseRow(2, new CloudRunSubmissionError('The connection was lost', true, 'row'));
    const { press, reconcileSubmission } = hosted();

    await press(rows(3));

    expect(reconcileSubmission).toHaveBeenCalledWith('row', 'wf', expect.anything());
    expect(message()).toContain('The connection was lost');
    expect(`${message()}${lastLine()}`).not.toMatch(/no run was started|row 2/i);
  });
});

/**
 * The tab's row on the website: a save or a run that names a revision is
 * refused with 409 once the row is at another. `reading` is the time between
 * the arrival of a submission and the moment the website reads the row for it.
 */
function websiteRow(initial: Workflow, reading: number) {
  let clock = Date.parse('2026-11-19T10:00:00.000Z');
  const stored = (wf: Workflow): WorkflowRow => ({
    id: 'wf', name: wf.name, description: wf.description || null,
    definition: structuredClone(workflowDefinition(wf)), updatedAt: new Date(clock += 1000).toISOString(),
  });
  let held = stored(initial);
  const saves: string[] = [];
  /** What the audit log was told of each save, and of each run. */
  const told: string[] = [];
  /** The entries the website makes of the saves: what each was told, and what differs between the row before it and after it. */
  const entries: Array<[told: string, changes: WorkflowChanges | null]> = [];
  const document = ({ name, description, definition }: WorkflowRow) => ({ ...definition, name, description });
  const read: string[] = [];
  website.listCloudWorkflows.mockImplementation(async () => [{ id: 'wf', name: held.name, description: null }]);
  website.getCloudWorkflow.mockImplementation(async () => rowToWorkflow(structuredClone(held)));
  website.saveCloudWorkflow.mockImplementation(async (wf: Workflow, context?: { expectedUpdatedAt?: string; audit?: object }) => {
    if (context?.expectedUpdatedAt !== held.updatedAt) throw new WebsiteApiError('Workflow changed since it was opened.', 409);
    const before = held;
    held = stored(wf);
    saves.push(wf.name);
    const audit = Object.keys(context.audit ?? {}).join();
    told.push(`${wf.name}:${audit}`);
    entries.push([audit, workflowChanges(document(before), document(held))]);
    return structuredClone(held);
  });
  website.submitCloudRun.mockImplementation(async (id: string, _compute: unknown, _inputs: unknown, _parameters: unknown, expected?: string, sheet?: boolean) => {
    await new Promise(resolve => { setTimeout(resolve, reading); });
    if (expected !== held.updatedAt) throw new CloudRunSubmissionError('Workflow changed after run review.', false, id, 409);
    read.push(held.name);
    told.push(`run${sheet ? ':sheet' : ''}`);
    return { runId: `run-${read.length}` };
  });
  return { saves, told, entries, read, name: () => held.name, file: () => (held.definition as unknown as Workflow).nodes[0].params?.file };
}

describe('the cloud workflow behind a sheet', () => {
  const open = sheetOf('Mine', [step('reads', 'input_file', { file: 'uploads/t/open__reads.fq' })]);
  const samples = [0, 1, 2].map(index => row(index, [step('reads', 'input_file', { file: reads(index) })]));
  const after = (milliseconds: number) => act(async () => { await vi.advanceTimersByTimeAsync(milliseconds); });

  /** The real editor with this workflow open, its save queue included. */
  async function editor() {
    const own = createStore();
    own.set(cloudConfigAtom, {
      editorMode: true, user: { id: 'user-a', name: 'A', email: 'a@example.test' }, team: { id: 'team-a', name: 'A' },
      accountUrl: null, clerkPublishableKey: null, oauth: null,
    });
    const hook = renderHook(() => useWorkflow(), {
      wrapper: ({ children }: { children: ReactNode }) => createElement(Provider, { store: own }, children),
    });
    await after(100);
    expect(hook.result.current.activeWorkflow.name).toBe('Mine');
    const { press } = hosted({ submit: (wf, options) => hook.result.current.submitRun(wf, options) });
    return { hook, press: () => { let started: string[] | undefined; void press(samples).then(ids => { started = ids; }); return () => started; } };
  }

  beforeEach(() => {
    vi.useFakeTimers();
    localStorage.clear();
    writeOpenWorkflows(['wf'], 'user-a.team-a', 'wf');
  });
  afterEach(() => { vi.useRealTimers(); });

  it('holds the tab\'s own content and name again after the last row', async () => {
    const site = websiteRow(open, 0);
    const { hook, press } = await editor();

    const started = press();
    await after(5000);

    expect(started()).toEqual(['run-1', 'run-2', 'run-3']);
    expect(site.read).toEqual(['S0', 'S1', 'S2']);
    expect([site.name(), site.file()]).toEqual(['Mine', 'uploads/t/open__reads.fq']);
    // None of it is an edit of the person's.
    expect(site.told).toEqual(['S0:sheet', 'run:sheet', 'S1:sheet', 'run:sheet', 'S2:sheet', 'run:sheet', 'Mine:sheet']);
    // Going back to this content later is one.
    act(() => hook.result.current.updateWorkflow(0, { name: 'Other' }));
    await after(5000);
    act(() => hook.result.current.updateWorkflow(0, { name: 'Mine' }));
    await after(5000);
    expect(site.told.slice(7)).toEqual(['Other:', 'Mine:']);
    expect(hook.result.current.cloudSaveStates).toEqual({});
    hook.unmount();
  });

  it('runs every row although the website reads it only after the tab\'s own save was due', async () => {
    const site = websiteRow(open, 1500);
    const { hook, press } = await editor();

    const started = press();
    await after(12_000);

    expect(started()).toEqual(['run-1', 'run-2', 'run-3']);
    expect(site.read).toEqual(['S0', 'S1', 'S2']);
    expect(site.name()).toBe('Mine');
    expect(hook.result.current.cloudSaveStates).toEqual({});
    hook.unmount();
  });

  it('saves what the person edits while a row is out, after its answer', async () => {
    const site = websiteRow(open, 4000);
    const { hook, press } = await editor();

    const started = press();
    await after(500);
    act(() => hook.result.current.updateWorkflow(0, { name: 'Mine, edited' }));
    await after(3000);
    // The row is still out: the edit waits.
    expect(site.saves).toEqual(['S0']);
    await after(20_000);

    expect(started()).toHaveLength(3);
    expect(site.read).toEqual(['S0', 'S1', 'S2']);
    expect(site.name()).toBe('Mine, edited');
    // The edit is a save of its own: the sheet does not hide it in the audit log.
    expect(site.told.filter(save => !save.endsWith(':sheet'))).toEqual(['Mine, edited:']);
    hook.unmount();
  });

  it.each([
    ['while the last row is out', 4000, 9000], ['after the last row, before the tab\'s content is put back', 0, 100],
  ])('puts down to whoever edited the workflow only what they changed: %s', async (_when, reading, time) => {
    for (const assistant of [false, true]) {
      const site = websiteRow(open, reading);
      const { hook, press } = await editor();
      press();
      await after(time);
      expect(site.saves.at(-1)).toBe('S2');
      act(() => {
        // As a proposal of the assistant is taken over (setApart).
        if (assistant) {
          workflowDocuments.setApart('wf');
          saveMarks.note('wf', 'assistant');
        }
        hook.result.current.updateWorkflow(0, { nodes: [step('reads', 'input_file', { file: 'uploads/t/open__reads.fq', format: 'fastq' })] });
      });
      await after(20_000);

      expect(site.entries.filter(([told]) => !told.includes('sheet'))).toEqual([[assistant ? 'assistant' : '', {
        added: [], removed: [], changed: [{ id: 'reads', type: 'input_file', params: ['format'] }], linksAdded: 0, linksRemoved: 0, moved: 0,
      }]]);
      expect(site.told.at(-2)).toBe('Mine:sheet');
      expect(hook.result.current.cloudSaveStates).toEqual({});
      hook.unmount();
    }
  });

  it('saves what the person edited before the sheet apart from its rows', async () => {
    const site = websiteRow(open, 0);
    const { hook, press } = await editor();
    act(() => hook.result.current.updateWorkflow(0, { name: 'Mine, edited' }));
    press();
    await after(5000);
    expect(site.told.slice(0, 2)).toEqual(['Mine, edited:', 'S0:sheet']);
    expect(site.told.at(-1)).toBe('Mine, edited:sheet');
    hook.unmount();
  });

  it('saves the tab again after a refused row', async () => {
    const site = websiteRow(open, 0);
    website.submitCloudRun.mockImplementation(async (id: string) => {
      await new Promise(resolve => { setTimeout(resolve, 2000); });
      throw new CloudRunSubmissionError('Not enough credits', false, id, 402);
    });
    const { hook, press } = await editor();

    const started = press();
    await after(1900);
    expect(site.saves).toEqual(['S0']);
    await after(5000);

    expect(started()).toEqual([]);
    expect(site.saves).toEqual(['S0', 'Mine']);
    expect(message()).toBe('From row 1 (S0) on, no run was started: Not enough credits');
    hook.unmount();
  });
});
