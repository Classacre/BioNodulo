// What a save says of itself for the audit log, once: that it takes a change of
// the editor's assistant along, or of others, or of the editor itself.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const website = vi.hoisted(() => ({ createCloudWorkflow: vi.fn(), getCloudWorkflow: vi.fn(), saveCloudWorkflow: vi.fn() }));
vi.mock('../../api/website', async importOriginal => ({ ...(await importOriginal<object>()), ...website }));
vi.mock('../../state/logging', () => ({ logError: vi.fn() }));

import { rowToWorkflow, WebsiteApiError, workflowDefinition } from '../../api/website';
import { CloudSaveQueue, type CloudSaveHost } from '../workflow/cloudSaveQueue';
import { WorkflowDocuments } from '../workflow/documents';
import { normalizeWorkflow, openedFromOutside, type OpenWorkflow } from '../workflow/openWorkflow';
import { saveMarks } from './saveMarks';

const SCOPE = 'user-a.team-a';
const REVISION = '2026-12-31T10:00:00.000Z';
const wf = (id: string, name: string): OpenWorkflow => normalizeWorkflow({
  id, version: '2.0', app: 'bionodulo', name, description: '', edges: [], outputs: {}, parameters: [],
  nodes: [{ id: 'a', type: 'fastqc', position: [0, 0], params: {} }],
});

function open(id: string) {
  const documents = new WorkflowDocuments();
  const host: CloudSaveHost = { documents, isMounted: () => true, currentScope: () => SCOPE, setRequestId: vi.fn(), onCreated: vi.fn() };
  const queue = new CloudSaveQueue(SCOPE, { expectedUserId: 'user-a', expectedTeamId: 'team-a' }, host);
  queue.trackServerRow(wf(id, 'saved'), REVISION);
  return queue;
}
/** Per save, the name it had and whether it said that the assistant made it. */
const marked = () => website.saveCloudWorkflow.mock.calls.map(([saved, context]) => [saved.name, Object.keys(context.audit ?? {}).join()]);
const saves = () => website.saveCloudWorkflow.mock.calls.map(([saved, context]) => [saved.name, context.audit?.assistant]);
const pass = (ms = 1200) => vi.advanceTimersByTimeAsync(ms);

beforeEach(() => {
  vi.useFakeTimers();
  vi.resetAllMocks();
  localStorage.clear();
  website.saveCloudWorkflow.mockResolvedValue({ updatedAt: REVISION });
});
afterEach(() => vi.useRealTimers());

describe('in the cloud', () => {
  it('the next save says it, and the one after it does not', async () => {
    const queue = open('one');
    saveMarks.note('one', 'assistant');
    queue.sync([wf('one', 'by the assistant'), wf('two', 'x')], false);
    await pass();
    queue.sync([wf('one', 'by hand')], false);
    await pass();
    expect(saves()).toEqual([['by the assistant', true], ['by hand', undefined]]);
  });

  it('the proposal is a save of its own, also when the person works on without a pause', async () => {
    const queue = open('busy');
    queue.sync([wf('busy', 'by hand, before')], false);
    await pass(600);
    queue.setApart('busy');
    saveMarks.note('busy', 'assistant');
    queue.sync([wf('busy', 'by the assistant')], false);
    for (let edit = 1; edit <= 5; edit += 1) {
      await pass(900);
      queue.sync([wf('busy', `by hand ${edit}`)], false);
    }
    await pass();
    expect(saves()).toEqual([['by hand, before', undefined], ['by the assistant', true], ['by hand 5', undefined]]);
  });

  it('an edit made while the proposal is on its way is not the assistant\'s', async () => {
    const queue = open('under-way');
    let answer!: (value: { updatedAt: string }) => void;
    website.saveCloudWorkflow.mockReturnValueOnce(new Promise(resolve => { answer = resolve; }));
    saveMarks.note('under-way', 'assistant');
    queue.sync([wf('under-way', 'by the assistant')], false);
    await pass();
    queue.sync([wf('under-way', 'by hand')], false);
    await pass();
    answer({ updatedAt: REVISION });
    await pass(0);
    expect(saves()).toEqual([['by the assistant', true], ['by hand', undefined]]);
  });

  it('a save whose answer was lost took the mark along, and the edit after it does not say it again', async () => {
    const queue = open('lost');
    const made = wf('lost', 'by the assistant');
    website.saveCloudWorkflow.mockRejectedValueOnce(new TypeError('network'));
    saveMarks.note('lost', 'assistant');
    queue.sync([made], false);
    await pass();
    const moved = { id: 'lost', name: made.name, description: null, definition: workflowDefinition(made), updatedAt: '2026-12-31T10:05:00.000Z' };
    website.saveCloudWorkflow.mockRejectedValueOnce(new WebsiteApiError('changed', 409));
    website.getCloudWorkflow.mockResolvedValueOnce(rowToWorkflow(moved));
    queue.sync([wf('lost', 'by hand')], false);
    await pass();
    // The refused one could not know; the one that was accepted does.
    expect(saves()).toEqual([['by the assistant', true], ['by hand', true], ['by hand', undefined]]);
  });

  it('a save that failed says it again', async () => {
    const queue = open('failing');
    website.saveCloudWorkflow.mockRejectedValueOnce(new WebsiteApiError('down', 503));
    saveMarks.note('failing', 'assistant');
    const made = wf('failing', 'by the assistant');
    queue.sync([made], false);
    await pass();
    queue.retry(made);
    await pass();
    expect(saves()).toEqual([['by the assistant', true], ['by the assistant', true]]);
  });

  it('a save made before the proposal does not say it, however long it takes, and does not use it up', async () => {
    const queue = open('slow');
    let answer!: (value: { updatedAt: string }) => void;
    website.saveCloudWorkflow.mockReturnValueOnce(new Promise(resolve => { answer = resolve; }));
    queue.sync([wf('slow', 'by hand')], false);
    await pass();
    // Another edit waits behind the save that is on its way when the proposal is applied.
    queue.sync([wf('slow', 'by hand, too')], false);
    await pass();
    saveMarks.note('slow', 'assistant');
    queue.sync([wf('slow', 'by the assistant')], false);
    answer({ updatedAt: REVISION });
    await pass();
    expect(saves()).toEqual([['by hand', undefined], ['by hand, too', undefined], ['by the assistant', true]]);
  });

  it('a second proposal while the first is on its way is said as well', async () => {
    const queue = open('twice');
    let answer!: (value: { updatedAt: string }) => void;
    website.saveCloudWorkflow.mockReturnValueOnce(new Promise(resolve => { answer = resolve; }));
    saveMarks.note('twice', 'assistant');
    queue.sync([wf('twice', 'first')], false);
    await pass();
    saveMarks.note('twice', 'assistant');
    answer({ updatedAt: REVISION });
    await pass(0);
    queue.sync([wf('twice', 'second')], false);
    await pass();
    expect(saves()).toEqual([['first', true], ['second', true]]);
  });

  it('a proposal that was taken back before it was saved leaves no mark on the next edit', async () => {
    const queue = open('undone');
    saveMarks.note('undone', 'assistant');
    queue.sync([wf('undone', 'by the assistant')], false);
    queue.sync([wf('undone', 'saved')], false);
    queue.sync([wf('undone', 'by hand')], false);
    await pass();
    expect(saves()).toEqual([['by hand', undefined]]);
  });

  it('a draft the assistant filled gets its row with the mark, and what it does meanwhile keeps one under the row\'s id', async () => {
    const queue = open('other');
    const draft = wf('draft', 'by the assistant');
    let created!: (row: unknown) => void;
    website.createCloudWorkflow.mockReturnValueOnce(new Promise(resolve => { created = resolve; }));
    saveMarks.note('draft', 'assistant');
    queue.sync([draft], true);
    expect(website.createCloudWorkflow.mock.calls[0][1]).toMatchObject({ audit: { assistant: true } });
    saveMarks.note('draft', 'assistant');
    created(rowToWorkflow({ id: 'row', name: draft.name, description: null, definition: workflowDefinition(draft), updatedAt: REVISION }));
    await pass(0);
    queue.sync([wf('row', 'more by the assistant')], true);
    await pass();
    expect(saves()).toEqual([['more by the assistant', true]]);
    expect(saveMarks.of('draft')).toEqual({});
  });

  it('what others did is said beside it', async () => {
    const queue = open('shared');
    saveMarks.note('shared', 'others');
    saveMarks.note('shared', 'assistant');
    queue.sync([wf('shared', 'by both')], false);
    await pass();
    queue.sync([wf('shared', 'by hand')], false);
    await pass();
    expect(marked()).toEqual([['by both', 'others,assistant'], ['by hand', '']]);
  });
});

describe('a row the editor brings up to date when it opens', () => {
  vi.setConfig({ testTimeout: 20_000 });
  const step = { id: 'a', type: 'fastqc', position: [0, 0] as [number, number], params: {} };
  /** The tab and the queue of a row that holds this. */
  function opened(id: string, definition: object) {
    const row = rowToWorkflow({ id, name: 'Older', description: null, definition: definition as never, updatedAt: REVISION });
    const { workflow, dropped } = openedFromOutside(row);
    const queue = open(id);
    queue.trackServerRow(workflow, REVISION, dropped > 0, row);
    const edit = async (description: string) => {
      queue.sync([{ ...workflow, description }], false);
      await pass();
      await vi.dynamicImportSettled();
      await pass(1);
    };
    return { queue, workflow, edit };
  }

  it('says so with the first save, and with that one only', async () => {
    const { edit } = opened('frames', { nodes: [step], edges: [], groups: [{ id: 'g', name: 'Calling', position: [-20, -20], width: 400, height: 300 }] });
    await edit('mine');
    await edit('mine, again');
    expect(marked()).toEqual([['Older', 'converted'], ['Older', '']]);
  });

  it('says nothing of a row that only lacks fields nobody filled in, or is as the editor writes it', async () => {
    await opened('sparse', { nodes: [step], edges: [] }).edit('mine');
    await opened('current', JSON.parse(JSON.stringify(workflowDefinition(wf('current', 'Older'))))).edit('mine');
    expect(marked()).toEqual([['Older', ''], ['Older', '']]);
  });

  it('says it when a run alone writes the row, whose links the editor cannot use', async () => {
    const { queue, workflow } = opened('links', { nodes: [step], edges: [{ source: 'a', target: 'nowhere' }] });
    void queue.saveNow(workflow);
    await pass(0);
    await vi.dynamicImportSettled();
    await pass(1);
    expect(marked()).toEqual([['Older', 'converted']]);
  });

  it('says it of inputs whose newer names the editor learned after the row was opened', async () => {
    const { queue, workflow, edit } = opened('inputs', { nodes: [step], edges: [] });
    queue.noteConversion('inputs', { ...workflow, nodes: [{ ...step, params: { older: 1 } }] }, workflow);
    await edit('mine');
    expect(marked()).toEqual([['Older', 'converted']]);
  });
});
