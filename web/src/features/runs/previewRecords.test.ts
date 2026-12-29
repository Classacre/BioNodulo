// What the previews on the canvas say after the page was loaded again, when
// they come from several runs that were submitted before.

import { act, cleanup, render } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { createElement } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import NodePreview from '../../components/canvas/NodePreview';
import { ApiError } from '../../api/client';
import { normalizeObjectInfo } from '../../hooks/data/useObjectInfo';
import { setLanguage } from '../../i18n';
import { nodePreviewsAtom } from '../../state/nodePreviews';
import { canvasRunAtom, canvasRunScopeAtom, getRuns, setRuns, updateRun } from '../../state/runs';
import type { RunRecord, Workflow } from '../../types';
import { stalePreviewsAtom, workflowLinksHashes, workflowParamsHashes } from '../runFeedback/runResults';
import { learnOlderInputs } from '../workflow/olderInputs';
import { askedRecords } from './previewRecords';
import { runRecordsFromQueueAndHistory } from './runActions';
import { completeShownRuns } from './storedRun';

const mocks = vi.hoisted(() => ({ apiGet: vi.fn() }));
vi.mock('../../api/client', async importOriginal => ({
  ...await importOriginal<typeof import('../../api/client')>(),
  apiGet: mocks.apiGet,
}));

const store = getDefaultStore();
const catalogue = normalizeObjectInfo({
  norm: {
    name: 'norm', display_name: 'Norm', category: 'x', output: ['VCF'], output_name: ['vcf'],
    input: { required: { input_file: ['STRING', {}] }, optional: {}, hidden: {} }, older_inputs: { vcf: { now: 'input_file' } },
  },
});

const workflow = (colour: string, patch: Partial<Workflow> = {}): Workflow => ({
  id: 'wf', version: '2.0', app: 'bionodulo', name: 'W', description: '', outputs: {}, parameters: [],
  nodes: [
    { id: 'count', type: 'x', position: [0, 0], params: { k: 1 } },
    { id: 'plot', type: 'x', position: [0, 0], params: { colour } },
    { id: 'other', type: 'x', position: [0, 0], params: {} },
  ],
  edges: [{ id: 'e', from: { node: 'count', output: 'table' }, to: { node: 'plot', input: 'table' } }],
  ...patch,
});

interface Row { run_id: string; plan: string[]; at: number; sent: unknown }
const listed = ({ run_id, plan, at }: Row) => ({
  run_id, workflow_id: 'wf', workflow_name: 'W', status: 'completed', created_at: at, started_at: at, finished_at: at + 1,
  execution_plan: plan, node_statuses: plan.map(node_id => ({ node_id, status: 'completed' })), artifacts: {},
  previews: Object.fromEntries(plan.map(node => [node, `/runs/${run_id}/${node}.png`])),
});

/** `r1` ran every step, then `r2` ran one step alone. */
const all: Row = { run_id: 'r1', plan: ['count', 'plot', 'other'], at: 100, sent: workflow('red') };
const alone: Row = { run_id: 'r2', plan: ['other'], at: 200, sent: workflow('blue') };

let records: Answers;
const recordOf = (row: Row) => ({
  ...listed(row), workflow: row.sent,
  result: {
    node_results: Object.fromEntries(row.plan.map(node => [node, { status: 'completed', outputs: { value: row.run_id } }])),
    // The list of runs names one file for each step, the record all of them.
    previews: row.plan.flatMap(node_id => ['first', node_id].map(name => ({ node_id, path: `/runs/${row.run_id}/${name}.png` }))),
  },
});
type Answers = Record<string, () => Promise<unknown>>;
const show = (shown: Workflow | null) => store.set(canvasRunScopeAtom, { workflow: shown, editorMode: false, cloudSources: new Map() });
/** The page is loaded again: the engine's list is there, but not what the runs were made with. */
const load = (rows: Row[], shown: Workflow, answers: Answers = {}) => {
  records = { ...Object.fromEntries(rows.map(row => [row.run_id, async () => recordOf(row)])), ...answers };
  setRuns(runRecordsFromQueueAndHistory(null, { history: [...rows].reverse().map(listed) }, 'Untitled'));
  completeShownRuns();
  show(shown);
};
const gone = async () => { throw new ApiError('gone', 404, 'Not Found', null); };
const asked = () => mocks.apiGet.mock.calls.map(([path]) => String(path).split('/').pop()).sort();
const settle = () => act(async () => { await new Promise(resolve => { setTimeout(resolve, 20); }); });
const from = () => Object.fromEntries(Object.entries(store.get(nodePreviewsAtom)).map(([node, { runId }]) => [node, runId]));
const outdated = () => [...store.get(stalePreviewsAtom)].sort();
/** What every run of `workflow('red')` carries that was submitted in this window. */
const made = { node_params_hash: workflowParamsHashes(workflow('red')), node_links_hash: workflowLinksHashes(workflow('red')) };
const run = (runId: string) => getRuns().find(item => item.run_id === runId) as RunRecord;

beforeEach(() => {
  learnOlderInputs(catalogue, () => {});
  mocks.apiGet.mockReset();
  mocks.apiGet.mockImplementation((path: string) => records[path.split('/').pop()!]());
});
afterEach(() => {
  cleanup();
  setRuns([]);
  show(null);
  askedRecords.clear();
});

const draw = () => render(createElement('div', {}, ...['count', 'plot', 'other'].map(nodeId => createElement(NodePreview, { key: nodeId, nodeId }))));
/** The word on each preview that has one, by the run and step its picture is of. */
const marks = () => Object.fromEntries([...document.querySelectorAll('.bio-node-preview')].flatMap(preview => {
  const mark = preview.querySelector('.bio-node-preview-stale');
  const [, runId, node] = /previews\/([^/]+)\/([^?]+)/.exec(preview.querySelector('img')!.getAttribute('src')!)!;
  return mark ? [[`${runId}/${node}`, mark.textContent]] : [];
}));

describe('a preview of an earlier run, after the page is loaded again', () => {
  it('still says that it was made before the last change', async () => {
    load([all, alone], workflow('blue'));
    draw();
    await settle();
    expect(from()).toEqual({ count: 'r1', plot: 'r1', other: 'r2' });
    expect(outdated()).toEqual(['plot']);
    expect(marks()).toEqual({ 'r1/plot': 'outdated' });
  });

  it('is not shown as current before it is compared, and a current one is never called outdated', async () => {
    let answer: (record: unknown) => void = () => {};
    load([all, alone], workflow('red'), { r1: () => new Promise(resolve => { answer = resolve; }) });
    const seen: string[][] = [];
    const stop = store.sub(stalePreviewsAtom, () => seen.push(outdated()));
    draw();
    expect(marks()).toEqual({ 'r1/count': 'not checked', 'r1/plot': 'not checked', 'r2/other': 'not checked' });
    await settle();
    expect(marks()).toEqual({ 'r1/count': 'not checked', 'r1/plot': 'not checked' });
    await act(async () => { answer(recordOf(all)); });
    await settle();
    stop();
    expect(marks()).toEqual({});
    expect(seen.flat()).toEqual([]);
  });

  it('says that it is not checked when its run is gone, and what to do', async () => {
    load([all, alone], workflow('blue'), { r1: gone });
    draw();
    await settle();
    expect(marks()).toEqual({ 'r1/count': 'not checked', 'r1/plot': 'not checked' });
    expect(document.querySelector('.bio-node-preview-stale')).toHaveAttribute(
      'title', 'The editor cannot tell whether this was made before your last change. Run again to be sure.');
    await act(() => setLanguage('es'));
    expect(marks()).toEqual({ 'r1/count': 'sin comprobar', 'r1/plot': 'sin comprobar' });
    await act(() => setLanguage('en'));
  });

  it.each([
    ['no workflow', null],
    ['a link that cannot be read', workflow('red', { edges: [{ from_node: 'count' }] as unknown as Workflow['edges'] })],
  ])('says that it is not checked when the record holds %s', async (_what, sent) => {
    load([{ ...all, sent }, alone], workflow('red'));
    draw();
    await settle();
    expect(marks()).toEqual({ 'r1/count': 'not checked', 'r1/plot': 'not checked' });
  });

  it('is compared after the next snapshot when its record could not be read before', async () => {
    load([all, alone], workflow('blue'), { r1: async () => { throw new TypeError('offline'); } });
    await settle();
    expect(outdated()).toEqual([]);
    records.r1 = async () => recordOf(all);
    completeShownRuns();
    await settle();
    expect(outdated()).toEqual(['plot']);
    expect(asked()).toEqual(['r1', 'r1', 'r2']);
  });

  it('is compared under the names the inputs have today', async () => {
    const step = (params: Record<string, unknown>) => ({ nodes: [{ id: 'plot', type: 'norm', position: [0, 0] as [number, number], params }], edges: [] });
    const old = { ...all, plan: ['plot'], sent: workflow('', step({ vcf: 'a.vcf' })) };
    load([old, alone], workflow('', step({ input_file: 'a.vcf' })));
    draw();
    await settle();
    expect(marks()['r1/plot']).toBeUndefined();
    act(() => show(workflow('', step({ input_file: 'b.vcf' }))));
    expect(marks()['r1/plot']).toBe('outdated');
  });
});

describe('the records the previews need', () => {
  it('are asked for once each, also when the runs and the workflow change', async () => {
    const rows: Row[] = Array.from({ length: 8 }, (_, index) => ({ run_id: `n${index}`, plan: [`a${index}`, `b${index}`, `c${index}`], at: index, sent: workflow('red') }));
    // The third is gone: it is not asked for again either.
    load(rows, workflow('red'), { n2: gone });
    await settle();
    updateRun('n1', { previews: { a1: '/runs/n1/other.png' } });
    show(workflow('blue'));
    show({ ...workflow('blue'), id: 'another' });
    show(workflow('blue'));
    await settle();
    expect(asked()).toEqual(rows.map(row => row.run_id));
  });

  it('are asked for once when a second snapshot comes before the answers', async () => {
    load([all, alone], workflow('blue'));
    completeShownRuns();
    completeShownRuns();
    await settle();
    expect(asked()).toEqual(['r1', 'r2']);
    expect(outdated()).toEqual(['plot']);
  });

  it('are not asked for of a run submitted here', async () => {
    setRuns(runRecordsFromQueueAndHistory(null, { history: [alone, all].map(listed) }, 'Untitled').map(item => ({ ...item, ...made })));
    completeShownRuns();
    show(workflow('blue'));
    await settle();
    expect(asked()).toEqual([]);
    expect(outdated()).toEqual(['plot']);
  });

  it('give the fingerprints and the pictures and nothing else, until the canvas shows the run itself', async () => {
    load([all, alone], workflow('blue'));
    const before = run('r1');
    await settle();
    const pictures = Object.fromEntries(all.plan.map(node => [node, ['/runs/r1/first.png', `/runs/r1/${node}.png`]]));
    expect(run('r1')).toEqual({ ...before, ...made, pictures });
    expect(run('r2').node_outputs).toEqual({ other: { value: 'r2' } });
    // The newer run is deleted from the list.
    setRuns(runs => runs.filter(item => item.run_id !== 'r2'));
    await settle();
    expect(store.get(canvasRunAtom)?.node_outputs.plot).toEqual({ value: 'r1' });
    expect(asked()).toEqual(['r1', 'r1', 'r2']);
    setRuns(runs => runs.map(item => ({ ...item })));
    await settle();
    expect(asked()).toHaveLength(3);
  });

  it('bring back no run that was deleted meanwhile', async () => {
    let answer: (record: unknown) => void = () => {};
    load([all, alone], workflow('blue'), { r1: () => new Promise(resolve => { answer = resolve; }) });
    await settle();
    setRuns(runs => runs.filter(item => item.run_id !== 'r1'));
    answer(recordOf(all));
    await settle();
    expect(getRuns().map(item => item.run_id)).toEqual(['r2']);
  });

  it('are compared also when the run on the canvas went on while its record was read', async () => {
    let answer: (record: unknown) => void = () => {};
    records = { r1: () => new Promise(resolve => { answer = resolve; }) };
    setRuns(runRecordsFromQueueAndHistory(null, { history: [listed(all)] }, 'Untitled').map(item => ({ ...item, status: 'pending' as const })));
    completeShownRuns();
    show(workflow('blue'));
    updateRun('r1', { status: 'running' });
    answer(recordOf(all));
    await settle();
    expect(run('r1').status).toBe('running');
    expect(outdated()).toEqual(['plot']);
    expect(asked()).toEqual(['r1']);
  });
});
