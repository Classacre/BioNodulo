// A save that takes a change of the editor's assistant along says so, once: the
// website's log and the one on this computer both go by it.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const website = vi.hoisted(() => ({ createCloudWorkflow: vi.fn(), getCloudWorkflow: vi.fn(), saveCloudWorkflow: vi.fn() }));
vi.mock('../../api/website', async importOriginal => ({ ...(await importOriginal<object>()), ...website }));
vi.mock('../../state/logging', () => ({ logError: vi.fn() }));

import { rowToWorkflow, WebsiteApiError, workflowDefinition } from '../../api/website';
import { CloudSaveQueue, type CloudSaveHost } from '../workflow/cloudSaveQueue';
import { WorkflowDocuments } from '../workflow/documents';
import { normalizeWorkflow, type OpenWorkflow } from '../workflow/openWorkflow';
import { assistantWork } from './assistantWork';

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
const saves = () => website.saveCloudWorkflow.mock.calls.map(([saved, context]) => [saved.name, context.byAssistant]);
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
    assistantWork.note('one');
    queue.sync([wf('one', 'by the assistant'), wf('two', 'x')], false);
    await pass();
    queue.sync([wf('one', 'by hand')], false);
    await pass();
    expect(saves()).toEqual([['by the assistant', true], ['by hand', undefined]]);
  });

  it('a save that failed says it again', async () => {
    const queue = open('failing');
    website.saveCloudWorkflow.mockRejectedValueOnce(new WebsiteApiError('down', 503));
    assistantWork.note('failing');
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
    assistantWork.note('slow');
    queue.sync([wf('slow', 'by the assistant')], false);
    answer({ updatedAt: REVISION });
    await pass();
    expect(saves()).toEqual([['by hand', undefined], ['by hand, too', undefined], ['by the assistant', true]]);
  });

  it('a second proposal while the first is on its way is said as well', async () => {
    const queue = open('twice');
    let answer!: (value: { updatedAt: string }) => void;
    website.saveCloudWorkflow.mockReturnValueOnce(new Promise(resolve => { answer = resolve; }));
    assistantWork.note('twice');
    queue.sync([wf('twice', 'first')], false);
    await pass();
    assistantWork.note('twice');
    answer({ updatedAt: REVISION });
    await pass(0);
    queue.sync([wf('twice', 'second')], false);
    await pass();
    expect(saves()).toEqual([['first', true], ['second', true]]);
  });

  it('a proposal that was taken back before it was saved leaves no mark on the next edit', async () => {
    const queue = open('undone');
    assistantWork.note('undone');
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
    assistantWork.note('draft');
    queue.sync([draft], true);
    expect(website.createCloudWorkflow.mock.calls[0][1]).toMatchObject({ byAssistant: true });
    assistantWork.note('draft');
    created(rowToWorkflow({ id: 'row', name: draft.name, description: null, definition: workflowDefinition(draft), updatedAt: REVISION }));
    await pass(0);
    queue.sync([wf('row', 'more by the assistant')], true);
    await pass();
    expect(saves()).toEqual([['more by the assistant', true]]);
    expect(assistantWork.of('draft')).toBeUndefined();
  });
});
